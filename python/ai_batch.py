#!/usr/bin/env python3
"""Sends the employer AI requests the server queued to Gemini's Batch API, and collects the answers.

    python3 python/ai_batch.py status                       # what's queued, sent, held for review and applied
    python3 python/ai_batch.py send --keys kyndryl,philips  # these employers only; refuses when none of them is queued
    python3 python/ai_batch.py send --all --dry-run         # what the next run would send and cost; sends nothing
    python3 python/ai_batch.py send --all --batch-size 200 --jobs 2 --max-spend 10   # the queue's next 400, at most $10
    python3 python/ai_batch.py resume                       # collect the jobs a stopped run left at Google
    python3 python/ai_batch.py review                       # large employers' answers waiting for review: the report
    python3 python/ai_batch.py release KEY [KEY ...] --note "checked ..."   # publish reviewed answers
    python3 python/ai_batch.py reask KEY --note "[12] is about another company"  # ask again with the reviewer's note
    python3 python/ai_batch.py discard KEY --note "..."     # drop a held answer (the employer can be asked again later)
    python3 python/ai_batch.py reopen KEY --note "..."      # a released answer back under review (it stays published meanwhile)
    python3 python/ai_batch.py fix KEY --set audit.third_party_auditing=some@20   # an answer the reviewer settled (then release)
    python3 python/ai_batch.py recheck-summaries --all --dry-run   # published answers' summary sentences: what checking them costs
    python3 python/ai_batch.py rewrite-summaries --all --dry-run   # published summaries the check cut too far: write them again
    python3 python/ai_batch.py apply-pay-rule --all --dry-run      # the pay rule (python/pay_level.py) on published answers
    python3 python/ai_batch.py reapply --all --dry-run             # published answers back to the server for scorecard v6 (free)

Replaces the send cell of server/notebooks/ai_batch.ipynb (2026-10-02, the user's go-ahead): a run sends only what it is
told to (--keys, or --all said out loud), never more than --max-spend by its estimate, and sends --jobs jobs at once. The
server writes the requests (queue.jsonl, manifest.json); this script researches each employer (search_first.py), sends
the prompts as Batch API jobs, checks the answers' claims (claim_check.py) and writes them to ai_batch_items, from which
the server applies them within a minute. Every job is recorded before it's sent, so `resume` can collect it after a stop.

Large employers (the user asked, 2026-10-02: "if we find that an employer is very large, then we do more searches & maybe
even more gemini accuracy checks"): LARGE_OPEN_ROLES or more open roles in the search index, or LARGE_EMPLOYEES or more
employees stated in their evidence. They get every cited claim checked by a stronger model, and a second opinion from
that model (the deep research profile, searches by period and kind of matter, goes to every employer since 2026-10-04); their answers are then held for a
person's review (`review`, `release`, `reask`) before the server sees them. CLAUDE.md asks Claude to read every one.
Since 2026-10-02 (the user's go-ahead, to halve their cost) the claim checks and second opinions go as Batch API jobs of
their own (tasks claim-check and second-opinion: half the live price, slower, which a held answer doesn't mind), and a
large employer's answer whose claims fail isn't asked again automatically: the review shows the failed claims, and the
reviewer re-asks with a note where they matter. An answer waits as 'checking' until both checks are in, then 'held'.

The negative-findings gate (2026-10-03, the user's call: "any time we say anything negative / serious about a company ...
we need to be really sure we get it right"; python/negative_gate.py): every other answer that publishes a finding against
the employer (a lawsuit, enforcement, a controversy, worker mistreatment, safety, harm) is held for the same checks. When
they're in, it's published at what both models find (a finding only one model gave is dropped when its check fails it),
or held for Claude's read-through: grave findings (severe legal matters, harassment or abuse, deaths, systemic harm, a
scam, misconduct naming a leader), and a finding only one model gave that its check upholds. `--no-negative-gate` turns
it off.

Every other answer's cited summary sentences are checked too (2026-10-02, the user's ask: the large employers' checks had
found 15% of summary sentences unsupported by their own source): a Batch API job of the cheap model (task summary-check),
while the answer waits (applied_at_ms CHECKING); sentences their evidence doesn't back are dropped, as unsupported
alarming claims are, and the answer then goes to the server. `recheck-summaries` does the same for answers published
before. A summary the check cuts too far (half its sentences or more, or under 80 words left) is written again from the
same evidence and its new sentences checked (2026-10-02, the user's ask); `rewrite-summaries` does it for summaries cut
before that.

Compensation follows the pay rule (2026-10-02, the user's call; python/pay_level.py): an employer whose own US job ads
show its pay level clearly gets that level, from an evidence item the research step adds, unless the model's cited level
is higher and its source holds up under the strict check (2026-10-06, the owner: the higher of the two); otherwise a
model's answer that differs from our estimate is checked against its source, strictly, and becomes `unknown` when the
source doesn't compare its pay with the market.

Before company AI is sent, two name checks hold employers back for a person to read: the name-clash check's staged renames
(python/name_clashes.py pending), and the agency check (2026-10-02, the user's ask): an employer whose ads mostly say it
hires for a client, and that server/data/middlemen.txt doesn't list (python/employer_names.py agencies).
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import concurrent.futures
import contextlib
import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import statistics
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import coordinator_auth  # noqa: E402  (2026-10-27: the coordinator's token and log)
import sqlite_retry  # noqa: E402  (2026-10-27, item 10: writers wait out a lock)

import claim_check  # noqa: E402
import live_site  # noqa: E402
import completeness  # noqa: E402
import negative_gate  # noqa: E402
import employer_ai as ea  # noqa: E402
import own_data  # noqa: E402
import pay_level  # noqa: E402
import pipeline_version  # noqa: E402
import scorecard  # noqa: E402
import search_first  # noqa: E402
import top_tiers  # noqa: E402
import impact_call  # noqa: E402
import scorecard_v11  # noqa: E402

SERVER_DIR = HERE.parent / 'server'
BATCH_DIR = Path(os.environ.get('AI_BATCH_DIR') or SERVER_DIR / 'cache' / 'ai_batch')
QUEUE_FILE = BATCH_DIR / 'queue.jsonl'
MANIFEST_FILE = BATCH_DIR / 'manifest.json'
RESEARCH_DIR = BATCH_DIR / 'research'   # search-first caches: searches, robots.txt signals, public records
JOBS_DIR = BATCH_DIR / 'jobs'           # each job's request file as sent, and its results file
REVIEW_DIR = BATCH_DIR / 'review'       # review reports for large employers' held answers
HEALTH_DIR = BATCH_DIR / 'health'       # each run's health record (health_report)
CACHE_DB = SERVER_DIR / 'cache' / 'scraped_jobs.sqlite'
# The server's company AI prompt template and the role details it fills in (SearchCompanyAiUnified.buildUnifiedCompanyAiPrompt).
PROMPT_TEMPLATE_FILE = SERVER_DIR / 'prompts' / 'company_ai_v8' / 'prompt.txt'
# The response schema python/export_scorecard.py wrote with that template: used in place of the manifest's, which the server
# writes from the schema it read at its last start (a template newer than the server's would be answered in the old shape).
SCHEMA_FILE = SERVER_DIR / 'prompts' / 'company_ai_v8' / 'schema.json'
ROLE_TEMPLATE = '- Company: {{COMPANY}}\n- Location: {{LOCATION}}\n- Job posting URL: {{SOURCE_URL}} (source: {{SOURCE}})\n{{EMPLOYER_CONTEXT}}'
ROLE_BLOCK = re.compile(r'^- Company: .*?(?=\n\n)', re.S | re.M)
INDEX_DB = SERVER_DIR / 'cache' / 'search_index.sqlite'

# ── Settings ────────────────────────────────────────────────────────────────────────────────────
TASKS = ['company-ai', 'employer-classification']
POLL_SECONDS = 60             # how often to check on a running job
MAX_TRIES_PER_REQUEST = 2     # a request whose answers failed this many times isn't sent again
SEARCH_CONCURRENCY = 8        # employers researched at once before a job is sent
PUBLIC_RECORD_SOURCES = ['osha', 'whd', 'sec', 'propublica', 'courtlistener', 'charity_commission',
                         'cms_hospitals', 'cms_nursing_homes', 'cms_home_health', 'college_scorecard', 'fda_recalls']  # free; a source without its key is skipped
NAME_CLASH_CHECK_HOURS = 24   # before sending company AI, look for employer name clashes at most this often (0: never)
# Large employers.
LARGE_OPEN_ROLES = 500        # open roles in the search index
LARGE_EMPLOYEES = 10_000      # employees stated in the employer's own evidence (what it is, public records)
DEEP_PROFILE = 'review_rich_v5_deep'
# The second opinion comes from another model than the main one (3.8 Flash since 2026-10-02, the user's call): 3.5 Flash,
# ~4 cents a large employer at the Batch API's price (3.8 Flash's was ~2 cents).
SECOND_OPINION_MODEL = 'gemini-3.5-flash'
THOROUGH_VERIFY_MODEL = 'gemini-3.8-flash'
# What a request costs, for --max-spend (the 2026-10-02 health check: ~1.7¢ an employer; a large one adds about 11
# searches, a longer prompt, a second opinion (~3¢ live) and every cited claim checked by a stronger model (~36 checks,
# ~10¢ live): measured ~20¢ with the automatic second attempt, ~8¢ with both checks in Batch API jobs and no second attempt).
# v7's prompt (2026-10-03) costs ~1.9c an answer, and the negative-findings gate checks about 60% of standard employers'
# answers like a large one's (~5c in Batch API jobs): ~5c on average.
# 2026-10-04: every employer gets the deep searches (~0.6c more in searches and a longer prompt): ~6c.
COST_STANDARD = 0.06
COST_LARGE = 0.12             # 2026-10-02, 3.8 Flash answers and a 3.5 Flash second opinion: 121 large employers at 11.7c
COST_CLASSIFICATION = 0.001
HELD = -1                     # applied_at_ms of an answer held for review: the server applies only rows where it's NULL
# Checks sent as Batch API jobs of their own: large employers' claims and second opinions, every other answer's summary
# sentences. Recorded in ai_batch_jobs only (never ai_batch_items, whose answers the server applies); what each request is
# for is in the job's .context.json beside its request file.
CHECK_TASKS = ('claim-check', 'second-opinion', 'summary-check', 'matter-list')
# Large employers' evidence read once more by the cheap model for every legal or regulatory matter in it (the user's call,
# 2026-10-03: "for large employers, add one cheap pass that lists every legal or regulatory matter in the evidence"): the
# review report lists them beside the answer, marking those its legal answers don't cite.
MATTER_LIST_MODEL = claim_check.MODEL
CHECKING = -2                 # applied_at_ms of an answer waiting for its summary check (the server applies only NULL)
SUMMARY_CHECK_MODEL = claim_check.MODEL   # the cheap model: a summary sentence against its own cited evidence
SUMMARY_CHECK_COST = 0.0007   # a check at the Batch API's price (~2,500 prompt and 250 output tokens of Flash-Lite, halved)
RECHECK_PREFIX = 'jsfg-company-ai-recheck-'   # copies of published answers whose summaries are checked again
# `send --asks N` (2026-10-04, off unless asked): each employer asked N times in one job, the answer kept being the one
# whose scores lie nearest the N answers' average (middle_answer). On the hand-scored sets, three asks with the middle one
# kept took the mean gap from 2.959 to 2.827 (development) and 3.105 to 2.794 (sealed), where keeping each question's
# usual answer was worse on the sealed set (experiments/2026-10-04_three_asks_consensus). It costs N calls an employer.
ASK_MARK = '~ask'
# The top tiers asked apart (8.35.0, the owner's go-ahead, 2026-10-05; python/top_tiers.py): each company-AI request goes with
# a small tier call keyed `key~tiers`, whose answer is merged into the main one before the checks.
TIER_CALL = True
TIER_MARK = '~tiers'
TIER_SHARE = 0.3   # a tier call's cost against a main answer's (its prompt is ~28% of the main prompt's length)
# Scorecard v11 (python/scorecard_v11.py, impact_call.py; the owner's redesign, 2026-10-07): each company-AI request also goes
# with an impact call keyed `key~impact`, on five searches of its own (impact_call.V11_QUERIES), whose medals go onto the main
# answer after the tiers (impact_call.merge). Off until v11 is adopted: it goes on with export_scorecard's v11 export (the
# v11 main prompt, `v11m`) and the v11 tier call.
IMPACT_CALL = scorecard_v11.ADOPTED
IMPACT_MARK = '~impact'
# The impact call writes the Impact summary too, from the facts behind its medals (impact_call.SUMMARY_INSTRUCTIONS; the main
# summary's cited harm sentences kept): with v11 (experiments/2026-10-07_v11_impact_summary: uncited claims 0.39 -> 0.01 and
# rule failures 0.19 -> 0.01 a summary).
IMPACT_SUMMARY = scorecard_v11.ADOPTED
IMPACT_SHARE = 0.6   # an impact call's cost against a main answer's (2026-10-07_v11_benchmark: ~$0.012 against ~$0.018)
# A summary the check cut too far is written again, live (claim_check.cut_too_far; the user's ask, 2026-10-02), by the
# main model: the whole evidence goes in, so ~2¢ a summary.
SUMMARY_REWRITE_MODEL = 'gemini-3.8-flash'
REWRITE_PREFIX = 'jsfg-company-ai-rewrite-'   # copies of published answers with summaries written again
REWRITE_LOCK = threading.Lock()   # rewrite_cut_summaries runs side by side in rewrite_summaries
# A run's health (health_report): a measure past its limit is flagged, or half again its median over earlier runs (by at
# least HEALTH_JUMP_FLOOR). Limits about 1.7 times the 500-employer pilot's (2026-10-02): 18% of other answers asked again,
# 0.08 claims dropped per answer, 1.3% not identified, no failures, large employers' median 3 failing claims and 16
# second-opinion differences, 2.7 cents an employer; the summary check's drop rate had no baseline yet.
HEALTH_LIMITS = {
    'failed requests': 0.02, 'not identified': 0.03, 'asked again after the claim check': 0.30,
    'claims dropped per answer (second attempt)': 0.20, 'summary sentences dropped': 0.30,
    'large: failing claims (median)': 6, 'large: second-opinion differences (median)': 25,
    # What the run spent against its own estimate for its mix (COST_LARGE and COST_STANDARD), so a run of large employers
    # isn't flagged for being one (2026-10-02: 121 large employers at 11.7c each passed a flat 5c limit).
    'cost against the estimate': 1.7,
}
HEALTH_JUMP_FLOOR = {'large: failing claims (median)': 2, 'large: second-opinion differences (median)': 4, 'cost against the estimate': 0.3}

TERMINAL = {'JOB_STATE_SUCCEEDED', 'JOB_STATE_PARTIALLY_SUCCEEDED', 'JOB_STATE_FAILED', 'JOB_STATE_CANCELLED', 'JOB_STATE_EXPIRED'}
FROM_CACHE = 'from-llm-cache'

# The same tables as server/src/llms/AiBatchResults.ts (AI_BATCH_TABLES_SQL): keep the two in step. ai_batch_review is
# this script's own: large employers' held answers and what their review found.
AI_BATCH_TABLES_SQL = """
  CREATE TABLE IF NOT EXISTS ai_batch_jobs (
    local_id TEXT PRIMARY KEY, job_name TEXT, task TEXT NOT NULL, model TEXT NOT NULL, request_count INTEGER NOT NULL,
    state TEXT NOT NULL, created_at_ms INTEGER NOT NULL, finished_at_ms INTEGER, collected INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER, output_tokens INTEGER
  );
  CREATE TABLE IF NOT EXISTS ai_batch_items (
    local_id TEXT NOT NULL, task TEXT NOT NULL, key TEXT NOT NULL, employer_name TEXT NOT NULL, prompt_version TEXT NOT NULL,
    prompt TEXT NOT NULL, answer TEXT, error TEXT, answered_at_ms INTEGER, applied_at_ms INTEGER, apply_error TEXT,
    PRIMARY KEY (local_id, task, key)
  );
  CREATE INDEX IF NOT EXISTS ai_batch_items_to_apply ON ai_batch_items (answered_at_ms) WHERE answer IS NOT NULL AND applied_at_ms IS NULL;
  -- 2026-10-31: hand_score.hand_local_id (every view, add and begin) looked a key up with a full scan of this table and its multi-KB prompts (57 ms a call)
  CREATE INDEX IF NOT EXISTS ai_batch_items_by_key ON ai_batch_items (key, task, answered_at_ms);
"""
REVIEW_TABLE_SQL = """
  CREATE TABLE IF NOT EXISTS ai_batch_review (
    local_id TEXT NOT NULL, task TEXT NOT NULL, key TEXT NOT NULL, employer_name TEXT NOT NULL, held_at_ms INTEGER NOT NULL,
    size_json TEXT, second_opinion TEXT, disagreements_json TEXT, claims_json TEXT, cost REAL,
    status TEXT NOT NULL DEFAULT 'held', reviewed_at_ms INTEGER, note TEXT,
    PRIMARY KEY (local_id, task, key)
  );
  CREATE INDEX IF NOT EXISTS ai_batch_review_by_key ON ai_batch_review (key, status, held_at_ms);
"""
# Added since: the matter list (MATTER_LIST_MODEL) of a large employer's evidence.
REVIEW_COLUMNS = {'matters_json': 'TEXT'}
# Checker holds (2026-10-26, the owner's ask; python/checker_holds.py): an employer-level hold a double checker places on an
# employer's live answer. Open while cleared_at_ms is NULL; the dev server refuses to start while any is open (the checker holds
# guardrail, DevGuardrails.ts). Same database as the review table; created here, with the review table, idempotently.
CHECKER_HOLDS_SQL = """
  CREATE TABLE IF NOT EXISTS checker_holds (
    id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, employer_name TEXT NOT NULL, held_by TEXT NOT NULL, reason TEXT NOT NULL,
    items TEXT, local_id TEXT NOT NULL, held_at_ms INTEGER NOT NULL, session TEXT, source TEXT NOT NULL DEFAULT 'hold',
    cleared_at_ms INTEGER, cleared_by TEXT, clear_note TEXT, fixed_local_id TEXT, cleared_session TEXT
  );
  CREATE INDEX IF NOT EXISTS checker_holds_open ON checker_holds (key) WHERE cleared_at_ms IS NULL;
"""
# Every answer carries the pipeline version that wrote it (python/pipeline_version.py; the owner's ask, 2026-10-04). Each
# run's connection gets TEMP triggers with its own version, stamping a row when it writes it and whenever it writes its
# answer, so no write path can miss it, and a run never stamps another's writes (the first version, triggers reading a
# shared row, would have stamped a running 8.24.1 send's answers with the version of whichever run started last). The
# server's writes (applied marks) carry no trigger.
def stamp_pipeline(db):
    """The pipeline_version column, and this connection's stamping triggers (see above)."""
    if 'pipeline_version' not in {row[1] for row in db.execute('PRAGMA table_info(ai_batch_items)')}:
        db.execute('ALTER TABLE ai_batch_items ADD COLUMN pipeline_version TEXT')
    version = pipeline_version.FULL.replace("'", "''")
    db.executescript(f"""
      DROP TRIGGER IF EXISTS main.ai_batch_items_pipeline_insert;
      DROP TRIGGER IF EXISTS main.ai_batch_items_pipeline_answer;
      DROP TRIGGER IF EXISTS temp.ai_batch_items_stamp_insert;
      DROP TRIGGER IF EXISTS temp.ai_batch_items_stamp_answer;
      CREATE TEMP TRIGGER ai_batch_items_stamp_insert AFTER INSERT ON main.ai_batch_items
      BEGIN UPDATE ai_batch_items SET pipeline_version = '{version}' WHERE rowid = NEW.rowid; END;
      CREATE TEMP TRIGGER ai_batch_items_stamp_answer AFTER UPDATE OF answer ON main.ai_batch_items
      BEGIN UPDATE ai_batch_items SET pipeline_version = '{version}' WHERE rowid = NEW.rowid; END;
    """)
    db.commit()


class Run:
    """One run's connections and what it spent."""

    def __init__(self, keys=None, model_override='', verify_claims=True, large=True, log=print, negative=True, asks=1):
        self._client = None   # 2026-10-31: built on first use (the `client` property). review/fix/release/reask/discard never call Gemini, and building it
        # (the SSL certificates are loaded three times) was 60% of a warm `review` call and an import of google.genai on every command
        self.db = sqlite_retry.connect(CACHE_DB)   # 2026-10-27 (item 10): busy timeout 60 s, and a write waits out a lock up to 5 minutes
        self.db.executescript(AI_BATCH_TABLES_SQL + REVIEW_TABLE_SQL + CHECKER_HOLDS_SQL)
        # An answer that will hide its employer has only its reasons checked (live_site; the owner's ask, 2026-10-06).
        self.spare_hidden = True
        have = {row[1] for row in self.db.execute('PRAGMA table_info(ai_batch_review)')}
        for column, kind in REVIEW_COLUMNS.items():
            if column not in have:
                self.db.execute(f'ALTER TABLE ai_batch_review ADD COLUMN {column} {kind}')
        stamp_pipeline(self.db)
        self.keys = set(keys or ())
        self.model_override = model_override
        self.verify_claims = verify_claims
        self.large_checks = large
        self.asks = max(1, int(asks or 1))   # company-AI asks an employer (ASK_MARK)
        self._ask_scorer = None
        self.held_back = set()
        self.pay = {}     # key -> pay_level.measure: its pay against the market, from its own job ads
        self.large = {}   # key -> size signals, for the requests of this run that count as large
        # The negative-findings gate (python/negative_gate.py): answers publishing a finding against the employer get the
        # large employers' checks, then are published at what both models find, or held for a person.
        self.negative_checks = negative and large
        self.negative = {}  # key -> negative_gate.findings, for this run's answers the gate holds
        self.checks = []  # jobs this run sent while collecting (checks, re-asks) and hasn't collected yet (finish_checks)
        # What the run's answers came to (health_report).
        self.stats, self.answered, self.unidentified = Counter(), set(), set()
        self.large_failures, self.opinion_differences = [], []
        self.spent = Counter()
        self.log = log

    @property
    def client(self):
        if self._client is None:
            from google import genai
            self._client = genai.Client(api_key=ea.read_api_key())
        return self._client

    @client.setter
    def client(self, value):
        self._client = value

    # ── The queue ───────────────────────────────────────────────────────────────────────────
    def load_manifest(self):
        """The server's task settings (prompt settings, model, research) without its queue; company AI's response schema is
        today's (SCHEMA_FILE), which goes with today's template (todays_template)."""
        manifest = json.loads(MANIFEST_FILE.read_text())
        task = (manifest.get('tasks') or {}).get('company-ai')
        if task and task.get('responseSchema') and SCHEMA_FILE.exists():
            task['responseSchema'] = json.loads(SCHEMA_FILE.read_text())
        return manifest

    def iter_queue(self, keys=None):
        """The server's queued requests, parsed one line at a time (the file is about 750 MB at 20,000 prompts: holding it
        whole cost a send 2 GB, 2026-10-04). keys: only these employers' requests; other lines are skipped on a scan of their
        raw "key" fields, without parsing them."""
        wanted = set(keys) if keys is not None else None
        # Split on newlines only: splitlines() also breaks lines at U+2028 and friends inside a prompt's text.
        with QUEUE_FILE.open('rb') as handle:
            for line in handle:
                if not line.strip():
                    continue
                if wanted is not None and not any(json.loads(match.group(1)) in wanted for match in QUEUE_KEY_FIELD.finditer(line)):
                    continue
                request = json.loads(line)
                if wanted is None or request.get('key') in wanted:
                    yield request

    def load_queue(self, keys=None, light=False):
        """(the manifest, the queued requests): all, or only `keys`' (iter_queue); light ones carry only what tells them
        apart and orders them (QUEUE_LIGHT_FIELDS), for counting."""
        requests = [{field: request[field] for field in QUEUE_LIGHT_FIELDS if field in request} if light else request
                    for request in self.iter_queue(keys)]
        return self.load_manifest(), requests

    def unavailable(self, answered_too=True):
        """(task, key, prompt version)s not to send: in a job still running, answered (applied, waiting to be, or held for
        review; not with answered_too=False, for keys named to be asked again), or failed too often since its latest applied
        answer (2026-10-07: Capital One's two failures of 2026-10-02, answered and applied since, had kept it out of the
        re-ask). A new prompt version is a new request."""
        rows = self.db.execute("""
          SELECT i.task, i.key, i.prompt_version,
                 MAX(j.collected = 0 AND j.state != 'NOT_SENT') AS in_flight,
                 MAX(i.answer IS NOT NULL AND i.apply_error IS NULL) AS answered,
                 SUM((i.error IS NOT NULL OR i.apply_error IS NOT NULL) AND COALESCE(i.answered_at_ms, 0) >= COALESCE(a.last_applied, 0)) AS failures
          FROM ai_batch_items i JOIN ai_batch_jobs j ON j.local_id = i.local_id
          LEFT JOIN (SELECT task, key, prompt_version, MAX(answered_at_ms) AS last_applied FROM ai_batch_items
                     WHERE applied_at_ms > 0 GROUP BY task, key, prompt_version) a
            ON a.task = i.task AND a.key = i.key AND a.prompt_version = i.prompt_version
          GROUP BY i.task, i.key, i.prompt_version""").fetchall()
        return {(task, key, version) for task, key, version, in_flight, answered, failures in rows
                if in_flight or (answered and answered_too) or (failures or 0) >= MAX_TRIES_PER_REQUEST}

    def cached_answer(self, request):
        """The server's LLM cache's answer to this very prompt, unless it was handed over before (and wasn't usable)."""
        handed_over = self.db.execute('SELECT 1 FROM ai_batch_items WHERE local_id = ? AND task = ? AND key = ? AND prompt_version = ?',
                                      (FROM_CACHE, *request_id(request))).fetchone()
        if handed_over:
            return None
        row = self.db.execute('SELECT answer FROM llm_answer_cache WHERE question = ? AND prompt_version = ?',
                              (request['prompt'].strip(), request['promptVersion'])).fetchone()
        return row[0] if row else None

    def hand_over_cached(self, requests):
        """Answers already paid for (the server's LLM cache): recorded as answered, for the server to apply."""
        if not requests:
            return
        with self.db:
            self.db.execute("""INSERT OR IGNORE INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                               VALUES (?, NULL, 'mixed', '', 0, 'JOB_STATE_SUCCEEDED', ?, 1)""", (FROM_CACHE, now_ms()))
            self.db.executemany("""INSERT OR REPLACE INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                                [(FROM_CACHE, r['task'], r['key'], r['employerName'], r['promptVersion'], r['prompt'], answer, now_ms()) for r, answer in requests])
        self.log(f'Handed over {len(requests)} answer(s) the LLM cache already had (no cost).')

    def pick_requests(self, task, count, hand_over=True):
        """The next `count` requests of a task: ones people asked for first, then the server's order (most open roles
        first); only the run's keys when it has some. Answers the LLM cache already has are handed over (not with
        hand_over=False, a dry run's). The queue is read twice, a line at a time (asked-for ones, then the rest), and
        only what's picked is kept."""
        skip = self.unavailable()
        picked, from_cache = [], []
        stale = []
        # One request per company: its spellings share one AI record on the server (EmployerNameAlias.ts), yet the queue
        # can hold several ("Cintas", "Cintas Corporation") and one whose company is answered under another spelling
        # ("Siemens AG"): 187 and 20 of 19,820 queued, 2026-10-08. Only the first in the server's order is asked.
        answered = self.answered_companies() if task == 'company-ai' else set()
        companies, same_company = set(), []
        keys = self.keys or None
        queued = (request for asked in (True, False) for request in self.iter_queue(keys) if bool(request.get('asked')) == asked)
        for request in queued:
            if len(picked) >= count:
                break
            if request['task'] != task or request_id(request) in skip or (task == 'company-ai' and request['key'] in self.held_back):
                continue
            if self.keys and request['key'] not in self.keys:
                continue
            if task == 'company-ai' and not self.has_jobs(request['key']):
                stale.append(request['key'])   # renamed or moved since the server queued it: its answer would reach no job
                continue
            company = canonical_name(request['key']) if task == 'company-ai' else ''
            if company and (company in answered or company in companies):
                same_company.append(request['key'])
                continue
            companies.add(company)
            answer = self.cached_answer(request)
            if answer:
                from_cache.append((request, answer))
                continue
            picked.append(request)
            skip.add(request_id(request))
            if len(picked) >= count:
                break
        if hand_over:
            self.hand_over_cached(from_cache)
        elif from_cache:
            self.log(f'{len(from_cache)} answer(s) the LLM cache already has would be handed over (no cost).')
        if stale:
            self.log(f'{len(stale)} queued employer(s) skipped: no job is filed under that name any more (renamed since the server '
                     f'queued it), e.g. {", ".join(stale[:5])}.')
        if same_company:
            self.log(f'{len(same_company)} queued spelling(s) skipped: their company is answered or asked under another spelling '
                     f'(one AI record per company), e.g. {", ".join(same_company[:5])}.')
        return picked

    def answered_companies(self):
        """The companies (canonical_name) the server has a usable answer for, under any spelling: a scorecard from the
        current prompt."""
        import export_scorecard
        try:
            rows = self.db.execute("SELECT employer_key FROM scraped_employer_cache WHERE prompt_version = ? AND scorecard_json != ''",
                                   (export_scorecard.PROMPT_VERSION,)).fetchall()
        except sqlite3.OperationalError:   # a database without the server's tables (tests, a fresh copy)
            return set()
        return {canonical_name(key) for (key,) in rows} - {''}

    def published_requests(self, keys):
        """Requests for employers whose published prompt-8.0 answers the server made itself before this runner (1 October
        2026: no claim checks, second opinion, pay rule or review). The server doesn't queue an employer it has an answer
        for, so these are built here: today's prompt template with the role details the server wrote into the published
        prompt (it builds its own prompts the same way). The user's go-ahead (2026-10-03) to ask the large ones again; their
        published answers stay until the new ones are released. An employer the server's cache doesn't have takes the role
        details of this runner's latest published answer for it."""
        template = PROMPT_TEMPLATE_FILE.read_text()
        if template.count(ROLE_TEMPLATE) != 1:
            raise SystemExit(f'{PROMPT_TEMPLATE_FILE} has no role details block to fill: nothing sent.')
        import export_scorecard
        version = export_scorecard.PROMPT_VERSION
        cache = sqlite3.connect(f'file:{CACHE_DB}?mode=ro', uri=True, timeout=60)
        skip, out, missing = self.unavailable(answered_too=False), [], []   # named to be asked again: an answer doesn't stop it
        for key in sorted(keys):
            row = cache.execute("SELECT question FROM llm_answer_cache WHERE prompt_version = ? AND question LIKE ? "
                                'ORDER BY updated_at_ms DESC LIMIT 1', (version, f'%\n- Company: {key}\n%')).fetchone()
            # An answer this runner published: the role details of its latest published prompt (2026-10-03: answers that
            # graded a suit the employer brought, asked again under the accused-only wording).
            row = row or self.db.execute("SELECT prompt FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND prompt_version = ? "
                                         'AND applied_at_ms > 0 ORDER BY answered_at_ms DESC LIMIT 1', (key, version)).fetchone()
            block = ROLE_BLOCK.search(row[0]) if row else None
            name = block.group(0).split('\n')[0].removeprefix('- Company: ').strip() if block else ''
            details = block.group(0) if block else ''
            if block and name.lower() != key:
                # A renamed employer (data/employer-renames.txt): its stored prompt names it as it was ("Sanford" for Sanford
                # Health; 33 of 1,667 published employers, 3 of the re-ask's top 100 left out, 2026-10-07). It is asked under
                # the name its answers carry now, with the same role details.
                current = self.db.execute("SELECT employer_name FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND applied_at_ms > 0 "
                                          'ORDER BY answered_at_ms DESC LIMIT 1', (key,)).fetchone()
                if current and (current[0] or '').strip().lower() == key:
                    name = current[0].strip()
                    rest = details.split('\n', 1)[1:]
                    details = '\n'.join([f'- Company: {name}', *rest])
            if not block or name.lower() != key:
                missing.append(key)
                continue
            request = {'task': 'company-ai', 'key': key, 'employerName': name, 'promptVersion': version,
                       'prompt': template.replace(ROLE_TEMPLATE, details)}
            if request_id(request) in skip or not self.has_jobs(key):
                missing.append(key)
                continue
            out.append(request)
        if missing:
            self.log(f'{len(missing)} key(s) without a published prompt-{version} answer to ask again (or with no jobs, or already '
                     f'sent): {", ".join(missing[:10])}')
        return out

    def has_jobs(self, key):
        """Whether the search index files any job under this very name (an answer to a name with none reaches nobody)."""
        if not INDEX_DB.exists():
            return True
        if not hasattr(self, '_index'):
            self._index = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
        return self._index.execute('SELECT 1 FROM jobs WHERE employer_key = ? LIMIT 1', (key,)).fetchone() is not None

    # ── Size ────────────────────────────────────────────────────────────────────────────────
    def open_roles(self, keys):
        """{key: open roles in the search index}: under the key itself, else under any spelling the server counts as the
        same employer (canonical_name, as EmployerNameAlias.ts: "GE Vernova, Inc." is "GE Vernova"); 0 when none."""
        if not INDEX_DB.exists():
            return {}
        index = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
        if not hasattr(self, '_by_canonical'):
            self._by_canonical = Counter()
            for name, count in index.execute('SELECT name, job_count FROM employers'):
                canonical = canonical_name(name)
                if canonical:
                    self._by_canonical[canonical] += int(count)
        out = {}
        for key in keys:
            row = index.execute('SELECT job_count FROM employers WHERE employer_key = ?', (key,)).fetchone()
            out[key] = max(int(row[0]) if row else 0, self._by_canonical.get(canonical_name(key), 0))
        return out

    # ── Research ────────────────────────────────────────────────────────────────────────────
    def search_tier(self, key):
        """'full' (17 requests) or 'lean' (10): how much paid searching an employer gets, by the jobs it lists
        (search_first.FULL_SEARCH_JOBS); a large employer always gets the full searches."""
        if key in self.large or not INDEX_DB.exists():
            return 'full'
        # Its own connection: research runs in worker threads, and a SQLite connection belongs to the thread that opened it.
        index = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
        jobs = index.execute('SELECT COUNT(*) FROM jobs WHERE employer_key = ?', (key,)).fetchone()[0]
        index.close()
        return 'full' if jobs >= search_first.FULL_SEARCH_JOBS else 'lean'

    def research(self, requests, config):
        """Search-first evidence for each request: {key: prompt to send}. Large employers (by open roles, or by the
        employees their standard evidence states) get the deep profile on top: its standard searches come from the cache."""
        search = config.get('searchFirst')
        if not search:
            return {r['key']: r['prompt'] for r in requests}
        common = dict(provider=search['provider'], one_request=search.get('oneRequest', False), public_records=PUBLIC_RECORD_SOURCES,
                      evidence=search.get('evidence'))
        standard = search_first.Researcher(RESEARCH_DIR, profile=search.get('profile'), **common)
        # Every employer gets the deep searches (the owner, 2026-10-04: "don't be afraid to expand the number of searches if
        # you find that improves the health of the system"). On 40 ordinary employers they found 402 more items about legal,
        # safety or harm matters, among them deaths and criminal pleas the standard searches missed (Ascension, Whataburger,
        # Walgreens, Bridgestone), for $0.006 an employer (experiments/2026-10-04_deep_research_for_everyone).
        deep = search_first.Researcher(RESEARCH_DIR, profile=DEEP_PROFILE, **common)
        lean = search_first.Researcher(RESEARCH_DIR, profile='lean_v1', **common)
        prompts, failed = {}, []
        self.pay.update(pay_level.measure({r['key']: r['employerName'] for r in requests if r['key'] not in self.pay}))

        def one(request):
            key = request['key']
            # The server built the request from the template it read at its last start: today's template, same role details.
            request = {**request, 'prompt': todays_template(request['prompt'])}
            # 9.31.0 (the owner, 2026-10-11): the standard profile's five facets are the deep profile's first five under other
            # objectives, so the cache held them as different requests and each employer paid for them twice. The deep
            # evidence is read here once, for the large check and own data as well (it contains the standard facets).
            tier = self.search_tier(key) if config.get('searchTiers') else 'full'
            researcher = deep if tier == 'full' else lean
            prompt, stats = researcher.augment(request['prompt'], request['employerName'], key, json_mode=bool(config.get('responseSchema')))
            cost = stats.get('search_cost', 0)
            deep_stats = stats
            # Our own data and filings (python/own_data.py), read before the large check: a filing's headcount counts too
            # (2026-10-04: Southern Company's 10-K states about 28,000 employees, its search evidence none, so it was never
            # reviewed and published a climate mission from its nuclear subsidiary's site).
            try:
                # Read with the research evidence (8.25.17: the template alone states no headcount, so a parent's 990 of 4
                # staff passed own_data.plausible for Logan Health's 4,800).
                measured = own_data.measure({key: (request['employerName'], prompt)}).get(key)
            except Exception as error:  # noqa: BLE001 - the model's answers stand
                self.log(f"  {request['employerName']}: own data not read ({str(error)[:100]})")
                measured = None
            if self.large_checks and key not in self.large:
                employees = max(stated_employees(prompt), filing_employees(measured))
                if employees >= LARGE_EMPLOYEES:
                    self.large[key] = {**self.large.get(key, {}), 'employees': employees}
            if key in self.large:
                self.large[key]['deep_results'] = deep_stats.get('kept', 0)
            # Its pay against the market, when its own job ads show it clearly: the answer's compensation comes from it.
            prompt, _ = pay_level.add_evidence(prompt, self.pay.get(key))
            # Pay transparency from its job ads, and its size, age and finances from its filings (python/own_data.py).
            try:
                prompt, _ = own_data.add_evidence(prompt, measured)
            except Exception as error:  # noqa: BLE001 - the model's answers stand
                self.log(f"  {request['employerName']}: own data not added ({str(error)[:100]})")
            # The top tiers' own search, as the last section (8.35.0): only the tier call reads it (top_tiers.main_prompt).
            if TIER_CALL:
                prompt, _, strengths_cost = top_tiers.add_strengths(standard, prompt, request['employerName'], key)
                cost += strengths_cost
            # v11: the impact call's five searches, last: only it reads them (impact_call.main_prompt).
            if IMPACT_CALL and tier == 'full':
                prompt, _, impact_cost = impact_call.add_v11_evidence(standard, prompt, request['employerName'], key)
                cost += impact_cost
            return key, prompt, cost

        with concurrent.futures.ThreadPoolExecutor(max_workers=SEARCH_CONCURRENCY) as pool:
            for future in concurrent.futures.as_completed([pool.submit(one, r) for r in requests]):
                try:
                    key, prompt, cost = future.result()
                except Exception as error:  # noqa: BLE001 - that employer waits for a later job
                    failed.append(str(error)[:120])
                    continue
                prompts[key] = prompt
                self.spent['research'] += cost
        standard.save()
        deep.save()
        large = sum(1 for r in requests if r['key'] in self.large and r['key'] in prompts)
        self.log(f"Researched {len(prompts)} employer(s), all with the deep searches ({large} large): ${self.spent['research']:.3f} in new searches so far, "
                 f"{len(failed)} search failure(s)" + (f' (e.g. {failed[0]})' if failed else ''))
        return prompts

    # ── Sending ─────────────────────────────────────────────────────────────────────────────
    def send_prepared(self, task, requests, prompts, local_id=None, asks=1):
        """Sends requests whose prompts are ready: records them, then sends the job. Returns its local id. asks > 1
        (company AI's first asking): each request goes `asks` times, the extra ones keyed `key~askN` (middle_answer)."""
        import agent_budget
        asks = asks if task == 'company-ai' else 1
        tiers = task == 'company-ai' and TIER_CALL
        medals = task == 'company-ai' and IMPACT_CALL
        agent_budget.guard(0.025 * len(requests) * (asks + (TIER_SHARE if tiers else 0) + (IMPACT_SHARE if medals else 0)),
                           f'a {task} Batch API job of {len(requests)} request(s)' + (f' asked {asks} times' if asks > 1 else ''))
        config = self.load_manifest()['tasks'][task]
        model = self.model_override or config['model']
        local_id = local_id or new_local_id(task)
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        source = JOBS_DIR / f'{local_id}.requests.jsonl'
        main = main_prompt if task == 'company-ai' else (lambda prompt: prompt)
        lines = [request_line(r, config, main(prompts[r['key']])) for r in requests]
        lines += [request_line({**r, 'key': f"{r['key']}{ASK_MARK}{n}"}, config, main(prompts[r['key']])) for n in range(2, asks + 1) for r in requests]
        if tiers:
            lines += [tier_line(r['key'], config, prompts[r['key']]) for r in requests if ROLE_BLOCK.search(prompts[r['key']])]
        if medals:
            lines += [impact_line(r['key'], config, prompts[r['key']]) for r in requests if ROLE_BLOCK.search(prompts[r['key']])]
        source.write_text(''.join(line + '\n' for line in lines), encoding='utf-8')
        # Recorded before Google hears of it, so a stop at any point can be picked up again (resume).
        with self.db:
            self.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms)
                               VALUES (?, NULL, ?, ?, ?, 'SENDING', ?)""", (local_id, task, model, len(requests), now_ms()))
            self.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt)
                                   VALUES (?, ?, ?, ?, ?, ?)""",
                                [(local_id, task, r['key'], r['employerName'], r['promptVersion'], prompts[r['key']]) for r in requests])
        job = self.submit(local_id, source, model)
        self.log(f'Sent {local_id}: {len(requests)} {task} request(s) to {model} as {job.name}')
        return local_id

    def submit(self, local_id, source, model):
        """Uploads a recorded job's request file and starts it at Google. One that doesn't start is marked NOT_SENT (its
        requests are free to go in another job) and the error raised."""
        from google.genai import types
        try:
            uploaded = self.client.files.upload(file=str(source), config=types.UploadFileConfig(display_name=local_id, mime_type='jsonl'))
            job = self.client.batches.create(model=model, src=uploaded.name, config={'display_name': local_id})
        except Exception:
            with self.db:
                self.db.execute("UPDATE ai_batch_jobs SET state = 'NOT_SENT', collected = 1 WHERE local_id = ?", (local_id,))
            raise
        with self.db:
            self.db.execute('UPDATE ai_batch_jobs SET job_name = ?, state = ? WHERE local_id = ?', (job.name, state_name(job), local_id))
        return job

    def find_job_name(self, local_id):
        """A job created just before a run stopped: found by the display name it was given."""
        for job in self.client.batches.list():
            if getattr(job, 'display_name', None) == local_id:
                return job.name
        return None

    def item_for_unknown_key(self, local_id, task, key, queued):
        """A result for a job this database didn't send (picked up by name): its request from the queue."""
        request = queued.get((task, key))
        if not request:
            self.log(f'  {key}: not in the queue any more; its answer is kept, but the server will not apply it.')
        self.db.execute("""INSERT OR IGNORE INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (local_id, task, key, (request or {}).get('employerName', key), (request or {}).get('promptVersion', ''), (request or {}).get('prompt', '')))

    def job_finished(self, local_id):
        """Whether a job is done at Google (its state recorded); one this database never named counts as done, for
        wait_and_collect to find or mark as never sent."""
        job_name = self.db.execute('SELECT job_name FROM ai_batch_jobs WHERE local_id = ?', (local_id,)).fetchone()[0]
        if not job_name:
            return True
        try:
            state = state_name(self.client.batches.get(name=job_name))
        except Exception as error:
            if not transient(error):
                raise
            self.log(f'{time.strftime("%H:%M:%S")} {local_id}: Google not reached ({type(error).__name__}), asked again next round')
            return False
        with self.db:
            self.db.execute('UPDATE ai_batch_jobs SET state = ? WHERE local_id = ?', (state, local_id))
        return state in TERMINAL

    def collect_as_finished(self, local_ids):
        """Collects each job as soon as it's done, whichever finishes first, the check jobs collecting sends included:
        Google runs a run's jobs side by side and finishes them in no set order (2026-10-04: the third of four was done
        three hours before the first, and waited behind it; then its gate checks waited for every answer job)."""
        waiting = list(local_ids)
        while waiting or self.checks:
            pool = waiting + [local_id for local_id in self.checks if local_id not in waiting]
            done = [local_id for local_id in pool if self.job_finished(local_id)]
            for local_id in done:
                if local_id in waiting:
                    waiting.remove(local_id)
                if local_id in self.checks:
                    self.checks.remove(local_id)
                self.wait_and_collect(local_id)   # a finished job is collected at once
            if (waiting or self.checks) and not done:
                self.log(f'{time.strftime("%H:%M:%S")} {len(waiting) + len(self.checks)} job(s) still running at Google')
                time.sleep(POLL_SECONDS)

    def wait_and_collect(self, local_id):
        """Waits for a job and saves its answers; company-AI answers are checked first, large employers' held for review
        while their checks run as jobs of their own (send_checks; those jobs are collected here too, by collect_checks)."""
        job_name, task = self.db.execute('SELECT job_name, task FROM ai_batch_jobs WHERE local_id = ?', (local_id,)).fetchone()
        if not job_name:
            job_name = self.find_job_name(local_id)
            if not job_name:
                with self.db:
                    self.db.execute("UPDATE ai_batch_jobs SET state = 'NOT_SENT', collected = 1 WHERE local_id = ?", (local_id,))
                self.log(f'{local_id} never reached Google: its requests can be sent again.')
                return
            with self.db:
                self.db.execute('UPDATE ai_batch_jobs SET job_name = ? WHERE local_id = ?', (job_name, local_id))
        while True:
            try:
                job = self.client.batches.get(name=job_name)
            except Exception as error:
                if not transient(error):
                    raise
                self.log(f'{time.strftime("%H:%M:%S")} {local_id}: Google not reached ({type(error).__name__}), asked again shortly')
                time.sleep(POLL_SECONDS)
                continue
            state = state_name(job)
            with self.db:
                self.db.execute('UPDATE ai_batch_jobs SET state = ? WHERE local_id = ?', (state, local_id))
            if state in TERMINAL:
                break
            self.log(f'{time.strftime("%H:%M:%S")} {local_id} ({job_name}): {state}')
            time.sleep(POLL_SECONDS)

        if task in CHECK_TASKS:
            self.collect_checks(local_id, task, job)
            return
        if not (job.dest and job.dest.file_name):   # failed, cancelled or expired: no results file
            reason = str(getattr(job, 'error', None) or state)
            with self.db:
                self.db.execute('UPDATE ai_batch_items SET error = ?, answered_at_ms = ? WHERE local_id = ? AND answer IS NULL AND error IS NULL',
                                (reason[:2000], now_ms(), local_id))
                self.db.execute('UPDATE ai_batch_jobs SET collected = 1, finished_at_ms = ? WHERE local_id = ?', (now_ms(), local_id))
            self.log(f'{local_id} ended {state}: {reason}')
            return

        raw = self.client.files.download(file=job.dest.file_name)
        (JOBS_DIR / f'{local_id}.results.jsonl').write_bytes(raw)
        queued = {}

        def queued_request(key):
            """The queue's request for a result this database didn't send (rare): read for that key alone."""
            if (task, key) not in queued:
                queued.update({(r['task'], r['key']): r for r in self.iter_queue({key})})
            return queued
        model = self.db.execute('SELECT model FROM ai_batch_jobs WHERE local_id = ?', (local_id,)).fetchone()[0]
        prompt_tokens = output_tokens = 0
        rows = []   # (key, answer text, problem)
        asked = {}  # key -> the answers its extra asks gave (send --asks)
        tier_answers = {}   # key -> its tier call's answer (8.35.0)
        impact_answers = {}   # key -> its impact call's answer (v11)
        for line in raw.decode('utf-8').splitlines():
            if not line.strip():
                continue
            result = json.loads(line)
            key = result.get('key')
            response = result.get('response') or {}
            usage = response.get('usageMetadata') or {}
            prompt_tokens += usage.get('promptTokenCount') or 0
            output_tokens += (usage.get('candidatesTokenCount') or 0) + (usage.get('thoughtsTokenCount') or 0)
            if TIER_MARK in (key or ''):
                tier_answers[key.split(TIER_MARK)[0]] = answer_text(response)
                continue
            if IMPACT_MARK in (key or ''):
                impact_answers[key.split(IMPACT_MARK)[0]] = answer_text(response)
                continue
            if ASK_MARK in (key or ''):
                asked.setdefault(key.split(ASK_MARK)[0], []).append(answer_text(response))
                continue
            if not self.db.execute('SELECT 1 FROM ai_batch_items WHERE local_id = ? AND key = ?', (local_id, key)).fetchone():
                with self.db:
                    self.item_for_unknown_key(local_id, task, key, queued_request(key))
            text = answer_text(response)
            problem = None if text else (result.get('error') or result.get('status') or {'finishReason': ((response.get('candidates') or [{}])[0]).get('finishReason'), 'note': 'no answer text'})
            rows.append((key, text, problem))
        if asked:
            rows = self.keep_middle_answers(local_id, rows, asked)
        if tier_answers:
            rows = self.merge_tiers(local_id, rows, tier_answers)
        if impact_answers:
            rows = self.merge_medals(local_id, rows, impact_answers)
        if task == 'company-ai' and self.large_checks:
            self.mark_large([key for key, text, _ in rows if text])
        if task == 'company-ai':
            self.answered |= {key for key, text, _ in rows if text}
            self.unidentified |= {key for key, text, _ in rows if text and not identified(text)}
        prices = ea.PRICES.get(model)
        if prices:   # the Batch API's price is half the live one
            self.spent['answers'] += (prompt_tokens * prices['input'] + output_tokens * prices['output']) / 1e6 / 2
        retry = {}
        if task == 'company-ai':
            rows = self.apply_pay_rule(local_id, rows)
            rows = self.apply_own_data(local_id, rows)
            rows = self.apply_own_words(local_id, rows)
            rows = self.uncite_not_found_lines(rows)
            rows, retry = self.window_reasks(local_id, rows)
        # Large employers' answers are held for review while their every cited claim and a second opinion are checked in
        # Batch API jobs of their own (send_checks, below). Other answers' intense claims are checked now, before the server
        # sees them (python/claim_check.py); one whose claims fail is asked once more with a stricter prompt.
        large = {key for key, text, _ in rows if text and task == 'company-ai' and self.large_checks and (key in self.large or self.is_large_on_record(key))}
        # Every other answer that publishes a finding against the employer goes through the negative-findings gate: the
        # same checks, then published at what both models find (ready), or held for a person.
        negative = self.negative_findings(local_id, [row for row in rows if row[0] not in large]) if task == 'company-ai' and self.negative_checks else {}
        gated = large | set(negative)
        if task == 'company-ai' and self.verify_claims:
            checked, more = self.verify_answers(local_id, [row for row in rows if row[0] not in gated])
            retry.update(more)
            rows = checked + [row for row in rows if row[0] in gated]
        held = self.hold_large(local_id, task, gated)
        # Every other answer waits while its cited summary sentences are checked (send_summary_checks, below).
        waiting = {key for key, text, _ in rows if text and key not in held} if task == 'company-ai' and self.verify_claims else set()
        answered = failed = 0
        with self.db:
            for key, text, problem in rows:
                if text:
                    self.db.execute('UPDATE ai_batch_items SET answer = ?, answered_at_ms = ?, applied_at_ms = ? WHERE local_id = ? AND key = ?',
                                    (text, now_ms(), HELD if key in held else CHECKING if key in waiting else None, local_id, key))
                    answered += 1
                else:
                    self.db.execute('UPDATE ai_batch_items SET error = ?, answered_at_ms = ? WHERE local_id = ? AND key = ?',
                                    (json.dumps(problem)[:2000], now_ms(), local_id, key))
                    failed += 1
            missing = self.db.execute("""UPDATE ai_batch_items SET error = 'no result line', answered_at_ms = ?
                                         WHERE local_id = ? AND answer IS NULL AND error IS NULL""", (now_ms(), local_id)).rowcount
            self.db.execute('UPDATE ai_batch_jobs SET collected = 1, finished_at_ms = ?, prompt_tokens = ?, output_tokens = ? WHERE local_id = ?',
                            (now_ms(), prompt_tokens, output_tokens, local_id))
        if task == 'company-ai':
            self.stats['failed'] += failed + missing - len(retry)
        self.log(f'{local_id}: {answered - len(held)} answer(s) saved' + (' (waiting for their summary check)' if waiting else ' for the server')
                 + f', {len(held & large)} large employer(s) held for review, {len(held - large)} through the negative-findings gate, '
                 + f'{failed + missing - len(retry)} failed' + (f', {len(retry)} asked again' if retry else '')
                 + f'; {prompt_tokens:,} prompt and {output_tokens:,} output tokens.')
        if held:
            self.send_checks(local_id, held)
        if waiting:
            self.send_summary_checks(local_id, waiting)
        if retry:   # collected with the run's other jobs as it finishes, not waited for here (it held up the rest)
            self.checks.append(self.send_prepared(task, [request for request, _ in retry.values()], {key: prompt for key, (_, prompt) in retry.items()}))

    def merge_medals(self, local_id, rows, impact_answers):
        """v11: each answer with its impact call's medals (impact_call.merge), before the checks."""
        out, merged = [], 0
        for key, text, problem in rows:
            if text and key in impact_answers:
                text, changed = impact_call.merge(text, impact_answers[key], summary=IMPACT_SUMMARY)
                merged += bool(changed)
            out.append((key, text, problem))
        self.log(f'{local_id}: medals from {len(impact_answers)} impact call(s), {merged} answer(s) with a medal')
        return out

    def merge_tiers(self, local_id, rows, tier_answers):
        """Each answer with the top tiers its tier call found and its own answers allow (top_tiers.merge); the checks after
        this read them like any other answer."""
        out, added = [], []
        for key, text, problem in rows:
            if text and key in tier_answers:
                text, changed = top_tiers.merge(text, tier_answers[key])
                added += [f'{key}: {change}' for change in changed]
            out.append((key, text, problem))
        self.log(f'{local_id}: {len(added)} top tier(s) from {len(tier_answers)} tier call(s)' + (f" (e.g. {'; '.join(added[:3])})" if added else ''))
        return out

    def keep_middle_answers(self, local_id, rows, asked):
        """Each employer asked more than once (send --asks): of its answers, the one middle_answer keeps; the first that
        answered when the scorer can't be built. An employer whose first asking failed takes another's answer."""
        info = {key: (name, prompt) for key, name, prompt in
                self.db.execute('SELECT key, employer_name, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,))}
        if self._ask_scorer is None:
            self._ask_scorer = review_scorer() or False
        out = []
        by_key = {key: (text, problem) for key, text, problem in rows}
        for key in list(by_key) + [key for key in asked if key not in by_key]:
            text, problem = by_key.get(key, (None, {'note': 'no result line for the first asking'}))
            texts = [t for t in [text, *asked.get(key, [])] if t]
            if not texts:
                out.append((key, text, problem))
                continue
            chosen = 0
            if len(texts) >= 3 and self._ask_scorer and key in info:
                name, prompt = info[key]
                chosen = middle_answer(key, texts, prompt, name, self._ask_scorer)
                self.stats['asked again: middle answer kept'] += 1
                self.stats['asked again: a later asking kept'] += chosen > 0
            out.append((key, texts[chosen], None))
        return out

    def window_reasks(self, local_id, rows):
        """New answers whose legal answers cite a source older than their window (claim_check.window_drops) are asked once
        more, told the window (the user's go-ahead, 2026-10-03: the citation gate would otherwise drop them and leave the
        matters inside the window ungraded); a second attempt isn't. Returns (rows to save, {key: (request, prompt)} to send)."""
        info = {key: (name, version, prompt) for key, name, version, prompt in
                self.db.execute('SELECT key, employer_name, prompt_version, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,))}
        out, retry = [], {}
        for key, text, problem in rows:
            stale = []
            if text and key in info and claim_check.WINDOW_MARKER not in info[key][2]:
                try:
                    stale = claim_check.window_drops(text, info[key][2])
                except (ValueError, TypeError):   # unparseable: the server reports it when it applies the answer
                    stale = []
            if not stale:
                out.append((key, text, problem))
                continue
            name, version, prompt = info[key]
            retry[key] = ({'key': key, 'employerName': name, 'promptVersion': version}, claim_check.window_prompt(prompt, stale))
            out.append((key, None, {'note': 'legal answers cited sources older than their windows: asked again',
                                    'stale': [list(entry) for entry in stale]}))
        self.stats['asked again (time window)'] += len(retry)
        if retry:
            self.log(f'{local_id}: {len(retry)} answer(s) graded the legal record from sources older than its window: asked again.')
        return out, retry

    def verify_answers(self, local_id, rows):
        """Checks answers' intense claims against their cited evidence (claim_check.check_answers), live. On a first
        attempt, an answer with an unsupported claim is asked again with a stricter prompt; on a second attempt, the claims
        that fail again are dropped (and logged to claim_checks/dropped.jsonl). Not for large employers (send_checks).
        Returns (rows to save, {key: (request, stricter prompt)} to send again)."""
        info = {key: (name, version, prompt) for key, name, version, prompt in
                self.db.execute('SELECT key, employer_name, prompt_version, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,))}
        items = [(key, info[key][0], text, info[key][2]) for key, text, _ in rows if text and key in info]
        checked = {}
        failures = claim_check.check_answers(self.client, items, claims_out=checked)
        self.stats['checked'] += sum(1 for key, *_ in items if claim_check.RETRY_MARKER not in info[key][2])
        self.spent['claim checks'] += sum((claim.get('verdict') or {}).get('cost') or 0 for claims in checked.values() for claim in claims)
        out, retry, dropped = [], {}, []
        for key, text, problem in rows:
            bad = failures.get(key) or []
            # The seriousness of its most serious legal matter, from that matter's check (claim_check.LEGAL_CHECK).
            gravity = claim_check.legal_gravity(checked.get(key))
            if not text or not bad:
                out.append((key, claim_check.with_gravity(text, gravity), problem))
            elif claim_check.RETRY_MARKER in info[key][2]:
                # The research records' floor stands whatever the check dropped (own_data.research_floor).
                kept, _ = own_data.research_floor(claim_check.drop_claims(text, bad), info[key][2])
                out.append((key, claim_check.with_gravity(kept, gravity), None))
                dropped += [{'employer': info[key][0], 'key': key, 'local_id': local_id, 'claim': claim['claim'], 'where': f"{claim['score']} {claim['kind']}: {claim['key']}",
                             'verdict': claim.get('verdict'), 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} for claim in bad]
            else:
                name, version, prompt = info[key]
                retry[key] = ({'key': key, 'employerName': name, 'promptVersion': version}, claim_check.strict_prompt(prompt, bad))
                out.append((key, None, {'note': 'unsupported claims: asked again with a stricter prompt',
                                        'claims': [claim['claim'][:200] for claim in bad]}))
        self.stats['asked again'] += len(retry)
        self.stats['claims dropped'] += len(dropped)
        if dropped:
            with (claim_check.OUT / 'dropped.jsonl').open('a') as log:
                log.writelines(json.dumps(row, ensure_ascii=False) + '\n' for row in dropped)
        self.log(f'{local_id}: checked {len(items)} answer(s): '
                 f'{sum(1 for f in failures.values() if f)} with unsupported claims' + (f', {len(retry)} asked again' if retry else '')
                 + (f', {len(dropped)} claim(s) dropped after a second attempt' if dropped else ''))
        return out, retry

    def mark_large(self, keys):
        """Marks the keys that count as large (open roles in the index, or employees stated in the prompt's evidence), so a
        job collected by a later run (resume) gets the same checks and hold as one sent by this run."""
        keys = [key for key in keys if key not in self.large]
        if not keys:
            return
        roles = self.open_roles(keys)
        marks = ','.join('?' * len(keys))
        prompts = dict(self.db.execute(f"SELECT key, prompt FROM ai_batch_items WHERE task = 'company-ai' AND key IN ({marks})", keys).fetchall())
        for key in keys:
            employees = stated_employees(prompts.get(key, ''))
            if roles.get(key, 0) >= LARGE_OPEN_ROLES or employees >= LARGE_EMPLOYEES:
                self.large[key] = {**({'open_roles': roles[key]} if roles.get(key, 0) >= LARGE_OPEN_ROLES else {}),
                                   **({'employees': employees} if employees >= LARGE_EMPLOYEES else {})}

    def is_large_on_record(self, key):
        """A large employer from an earlier run (its first answer was held): its stricter second attempt is held too. An
        answer the negative-findings gate held doesn't make its employer large."""
        for (size,) in self.db.execute('SELECT size_json FROM ai_batch_review WHERE key = ?', (key,)):
            marker = json.loads(size or '{}') or {}
            if marker.get('gate') != 'negative' and marker.get('hold') != 'hand_switch':   # 2026-10-26: the hand switch's hold is no size
                return True
        return False

    def negative_findings(self, local_id, rows):
        """{key: negative_gate.findings} for the answers (rows: [(key, text, problem)]) that publish a finding against the
        employer (python/negative_gate.py)."""
        keys = [key for key, text, _ in rows if text and identified(text)]
        if not keys:
            return {}
        info = {key: (name, prompt) for key, name, prompt in self.db.execute(
            f"SELECT key, employer_name, prompt FROM ai_batch_items WHERE local_id = ? AND key IN ({','.join('?' * len(keys))})", (local_id, *keys))}
        texts = {key: text for key, text, _ in rows}
        out = {}
        for key in keys:
            name, prompt = info.get(key, ('', ''))
            try:
                found = negative_gate.findings(texts[key], prompt, name)
            except (TypeError, ValueError, KeyError):
                continue
            # An answer with nothing against the employer whose evidence holds a death suit no legal answer cites gets the
            # gate's checks too (9.2.11): its matter list says whose suit it is, and a death the employer is accused of
            # holds it for a person (9.2.9). Pizza Hut's answer had left AP's "Pizza Hut sued after Kansas woman dies".
            if not found['negative']:
                found['negative'] = [f'evidence: a death suit no legal answer cites [{n}]' for n in uncited_death_items(texts[key], prompt)]
            if found['negative']:
                out[key] = found
        self.negative.update(out)
        self.stats['negative-findings gate'] += len(out)
        return out

    # ── Large employers: held while their checks run ────────────────────────────────────────
    def hold_large(self, local_id, task, keys):
        """Large employers' answers are held for a person's review: a review row 'checking' until its claims and a second
        opinion are in (send_checks, collect_checks), then 'held', ready to read. Returns the held keys."""
        keys = sorted(keys)
        if not keys or not self.large_checks:
            return set()
        names = dict(self.db.execute(f"SELECT key, employer_name FROM ai_batch_items WHERE local_id = ? AND key IN ({','.join('?' * len(keys))})",
                                     (local_id, *keys)).fetchall())
        self.stats['held'] += len(keys)
        with self.db:
            self.db.executemany("""INSERT OR REPLACE INTO ai_batch_review (local_id, task, key, employer_name, held_at_ms, size_json, status)
                                   VALUES (?, ?, ?, ?, ?, ?, 'checking')""",
                                [(local_id, task, key, names.get(key, key), now_ms(), json.dumps(self.size_of(key))) for key in keys])
        return set(keys)

    def size_of(self, key):
        """What the review row records about why an answer is held: a large employer's size signals, or the
        negative-findings gate's findings."""
        if key in self.large or key not in self.negative:
            return self.large.get(key) or {}
        return {'gate': 'negative', **self.negative[key]}

    def send_checks(self, local_id, keys, parts=('claims', 'opinion', 'matters')):
        """Checks held answers (of job local_id) in Batch API jobs, at half the live price: every cited claim by
        THOROUGH_VERIFY_MODEL (a claim checked before comes from claim_checks/verdicts.jsonl), and a second opinion from
        SECOND_OPINION_MODEL on the same prompt. Returns the jobs' local ids; finish_checks (or `resume`) collects them."""
        keys = sorted(keys)
        rows = self.db.execute(f"""SELECT key, employer_name, prompt, answer FROM ai_batch_items
                                   WHERE local_id = ? AND answer IS NOT NULL AND key IN ({','.join('?' * len(keys))})""", (local_id, *keys)).fetchall()
        if not rows:
            return []
        sent = []
        if 'claims' in parts:
            # An answer that will hide its employer has only its reasons checked (live_site); `ready` checks the rest if none
            # holds. A review row marked full_check (that second round) is checked in full.
            full = {key for key, size in self.db.execute(f"""SELECT key, size_json FROM ai_batch_review WHERE local_id = ?
                                                          AND key IN ({','.join('?' * len(keys))})""", (local_id, *keys))
                    if (json.loads(size or '{}') or {}).get('full_check')}
            only = {key: reasons for key, _, prompt, answer in rows
                    if self.spare_hidden and key not in full and (reasons := live_site.hide_reasons(answer, prompt))}
            employers, requests, lines = self.check_requests(rows, THOROUGH_VERIFY_MODEL, lambda claim: self.verify_claims, only=only)
            if lines:
                sent.append(self.send_check_job('claim-check', THOROUGH_VERIFY_MODEL, lines, {'parent': local_id, 'employers': employers, 'requests': requests}))
            else:   # nothing new to check: the claims are complete now
                self.save_claims(local_id, employers, {})
        if 'opinion' in parts:
            config = self.load_manifest()['tasks']['company-ai']
            # The main prompt, as the first answer had it (8.35.0: the tiers' search is the tier call's alone).
            lines = [request_line({'key': key}, config, main_prompt(prompt)) for key, _, prompt, _ in rows]
            sent.append(self.send_check_job('second-opinion', SECOND_OPINION_MODEL, lines, {'parent': local_id, 'keys': [key for key, *_ in rows]}))
        if 'matters' in parts:
            lines = [json.dumps({'key': key, 'request': completeness.matter_request(name, prompt)}, ensure_ascii=False) for key, name, prompt, _ in rows]
            sent.append(self.send_check_job('matter-list', MATTER_LIST_MODEL, lines, {'parent': local_id, 'keys': [key for key, *_ in rows]}))
        self.checks += sent
        return sent

    def check_requests(self, rows, model, select, missing_fails=False, only=None):
        """Checking answers' claims: ({key: [claims]}, {request key: where it goes}, [request lines]). rows: [(key, name,
        prompt, answer)]; `select` keeps the claims to check (claim_check.answer_claims, every cited one). A claim checked
        before takes its verdict from claim_checks/verdicts.jsonl; one whose evidence numbers aren't in the prompt is never
        sent, and with missing_fails it fails (a citation of nothing). `only` ({key: {(part, question)}}): for those employers,
        only the claims on those answers are checked, the rest marked skipped (live_site: the answer hides the employer)."""
        cache = claim_check.load_cache()
        employers, requests, lines = {}, {}, []
        for key, name, prompt, answer in rows:
            claims, evidence = [], {}
            try:
                claims, evidence = claim_check.answer_claims(name, answer, prompt, thorough=True)
            except (ValueError, TypeError) as error:  # unparseable: the server or the review report says so
                self.log(f'  {name}: claims not checked ({str(error)[:80]})')
            claims = [claim for claim in claims if select(claim)]
            reasons = (only or {}).get(key)
            for index, claim in enumerate(claims):
                if claim.get('verdict'):   # failed a check that needs no model (claim_check.pay_attribution)
                    continue
                if reasons and (claim.get('score'), str(claim.get('key') or '').partition(':')[0]) not in reasons:
                    claim['verdict'] = live_site.skipped_verdict(reasons)
                    continue
                if not (claim['cited'] and any(n in evidence for n in claim['cited'])):
                    if missing_fails and claim['cited']:
                        claim['verdict'] = {'verdict': 'not_supported', 'reason': 'its evidence numbers are not in the prompt', 'quote': ''}
                    continue
                cache_key, check_prompt, schema = claim_check.verification_request(name, claim, evidence, model)
                if cache_key in cache:
                    claim['verdict'] = cache[cache_key]
                    continue
                requests[f'{key}#{index}'] = {'employer': key, 'index': index, 'cache_key': cache_key}
                lines.append(json.dumps({'key': f'{key}#{index}', 'request': {
                    'contents': [{'role': 'user', 'parts': [{'text': check_prompt}]}],
                    'generationConfig': {'responseMimeType': 'application/json', 'responseSchema': schema, 'temperature': 0}}}, ensure_ascii=False))
            employers[key] = claims
        return employers, requests, lines

    def send_summary_checks(self, local_id, keys):
        """Checks the cited summary sentences of answers (of job local_id) waiting as CHECKING, in a Batch API job of the
        cheap model; collect_checks then drops the sentences their evidence doesn't back and hands the answers to the
        server (finish_summaries). Returns the job's local id, or None when nothing new needs checking (done now)."""
        keys = sorted(keys)
        rows = self.db.execute(f"""SELECT key, employer_name, prompt, answer FROM ai_batch_items
                                   WHERE local_id = ? AND applied_at_ms = {CHECKING} AND key IN ({','.join('?' * len(keys))})""", (local_id, *keys)).fetchall()
        if not rows:
            return None
        employers, requests, lines = self.check_requests(rows, SUMMARY_CHECK_MODEL, lambda claim: claim.get('mode') in ('summary', 'rule'), missing_fails=True)
        if not lines:
            self.finish_summaries(local_id, employers)
            return None
        job = self.send_check_job('summary-check', SUMMARY_CHECK_MODEL, lines, {'parent': local_id, 'employers': employers, 'requests': requests})
        self.checks.append(job)
        return job

    def finish_summaries(self, local_id, employers):
        """Answers waiting for their summary check (CHECKING), their sentences checked: those their evidence doesn't back
        dropped (logged to claim_checks/dropped.jsonl), then handed to the server. A copy made to check a published answer
        again (recheck-summaries) that loses nothing is deleted rather than published again."""
        stored = {key: (name, prompt, answer) for key, name, prompt, answer in self.db.execute(
            f'SELECT key, employer_name, prompt, answer FROM ai_batch_items WHERE local_id = ? AND applied_at_ms = {CHECKING}', (local_id,))}
        recheck = local_id.startswith(RECHECK_PREFIX)
        dropped, released, unchanged, outcome = [], 0, 0, {}
        # The new answers first (a summary cut too far is written again, live), outside the write: the server writes here too.
        for key, sentences in employers.items():
            if key not in stored:
                continue
            name, prompt, answer = stored[key]
            bad = [claim for claim in sentences if claim_check.failed(claim)]
            if recheck and not bad:
                outcome[key] = None
                continue
            new = claim_check.drop_claims(answer, bad) if bad else answer
            cut = claim_check.cut_too_far(answer, new, bad) if bad else {}
            new = self.rewrite_cut_summaries(local_id, key, name, prompt, new, cut) if cut else new
            # A rewritten summary's sentences name their sources as they are too.
            outcome[key] = (claim_check.named_sources(new, prompt, name)[0], bad)
        with self.db:
            for key, result in outcome.items():
                if result is None:
                    self.db.execute('DELETE FROM ai_batch_items WHERE local_id = ? AND key = ?', (local_id, key))
                    unchanged += 1
                    continue
                answer, bad = result
                self.db.execute(f'UPDATE ai_batch_items SET answer = ?, answered_at_ms = ?, applied_at_ms = NULL WHERE local_id = ? AND key = ? AND applied_at_ms = {CHECKING}',
                                (answer, now_ms(), local_id, key))
                released += 1
                dropped += [{'key': key, 'local_id': local_id, 'stage': 'summary check', 'claim': claim['claim'], 'where': f"{claim['score']} summary",
                             'verdict': claim.get('verdict'), 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} for claim in bad]
        if dropped:
            claim_check.OUT.mkdir(exist_ok=True)
            with (claim_check.OUT / 'dropped.jsonl').open('a') as log:
                log.writelines(json.dumps(row, ensure_ascii=False) + '\n' for row in dropped)
        checked = sum(len(sentences) for key, sentences in employers.items() if key in stored)
        self.stats['summary sentences checked'] += checked
        self.stats['summary sentences dropped'] += len(dropped)
        self.log(f'{local_id}: summary sentences checked: {checked} in {len([k for k in employers if k in stored])} answer(s), {len(dropped)} dropped '
                 f'({len({row["key"] for row in dropped})} answers); {released} answer(s) handed to the server'
                 + (f', {unchanged} left as published (nothing to drop)' if recheck else '') + '.')
        return dropped

    def apply_pay_rule(self, local_id, rows):
        """The pay rule on new answers (python/pay_level.py; the user's call, 2026-10-02): a prompt with a pay item sets
        compensation to its level, unless the model's cited level is higher and holds up under the strict check (2026-10-06,
        the owner: the higher of the two stands); otherwise a cited level that differs from our estimate's is checked against its source,
        strictly (live, by the summary check's model), and becomes `unknown` when the source doesn't compare this
        employer's pay with the market. rows: [(key, answer text, problem)]. Logged to claim_checks/pay_rule.jsonl."""
        stored = {key: (name, prompt) for key, name, prompt in self.db.execute(
            'SELECT key, employer_name, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,))}
        missing = {key: stored[key][0] for key, text, _ in rows if text and key in stored and key not in self.pay}
        if missing:
            self.pay.update(pay_level.measure(missing))
        cache_path = claim_check.OUT / 'verdicts.jsonl'
        claim_check.OUT.mkdir(exist_ok=True)
        cache = claim_check.load_cache(cache_path)
        out, log = [], []
        for key, text, problem in rows:
            if not text or key not in stored:
                out.append((key, text, problem))
                continue
            name, prompt = stored[key]
            measured = self.pay.get(key)
            new, what = pay_level.apply(text, prompt, measured)
            entry = {'key': key, 'local_id': local_id, 'outcome': what, 'jobs': (measured or {}).get('jobs'), 'estimate': (measured or {}).get('estimate'),
                     'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
            try:
                entry['model'] = ((json.loads(text).get('rubric') or {}).get('qualityOfLife') or {}).get('compensation')
            except (ValueError, AttributeError):
                pass
            if what in ('check', 'check higher'):
                claim, evidence = pay_level.double_check_claim(text), claim_check.evidence_items(prompt)
                if claim and any(n in evidence for n in claim['cited']):
                    fresh = claim_check.verification_request(name, claim, evidence)[0] not in cache
                    try:
                        claim['verdict'] = claim_check.verify(self.client, name, claim, evidence, cache, cache_path)
                    except Exception as error:  # noqa: BLE001  (unchecked: the answer stays as the model gave it)
                        entry['error'] = str(error)[:200]
                        claim = None
                    if claim:
                        self.spent['summary checks'] += (claim['verdict'].get('cost') or 0) if fresh else 0
                        entry['verdict'] = claim['verdict'].get('verdict')
                        entry['reason'] = (claim['verdict'].get('reason') or '')[:300]
                higher = what == 'check higher'
                if higher and not (claim and claim.get('verdict') and not claim_check.failed(claim)):
                    # The model's higher level didn't hold up (or couldn't be checked): our measured level stands.
                    new, what = pay_level.set_measured(text, prompt), 'set: the higher level failed its check'
                elif claim and claim_check.failed(claim):
                    new, what = claim_check.drop_claims(text, [claim]), 'unknown after the double check'
                elif claim and claim.get('verdict'):
                    what = 'kept the higher level after the double check' if higher else 'kept after the double check'
                entry['outcome'] = what
            self.stats[f'compensation: {what}'] += 1
            log.append(entry)
            out.append((key, new, problem))
        with (claim_check.OUT / 'pay_rule.jsonl').open('a') as handle:
            handle.writelines(json.dumps(entry, ensure_ascii=False) + '\n' for entry in log)
        counts = Counter(entry['outcome'] for entry in log)
        self.log(f"{local_id}: pay rule: " + ', '.join(f'{n} {what}' for what, n in counts.most_common()) + '.')
        return out

    def apply_own_data(self, local_id, rows):
        """Our own data and filings (python/own_data.py: pay transparency, size, age, finances) and what the evidence's records
        show and the answer left out (python/completeness.py) on new answers. rows: [(key, answer text, problem)]. Logged
        to claim_checks/own_data.jsonl and completeness.jsonl."""
        stored = {key: (name, prompt) for key, name, prompt in self.db.execute(
            'SELECT key, employer_name, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,))}
        out, owned, completed, named = [], [], [], []
        at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
        for key, text, problem in rows:
            if not text or key not in stored:
                out.append((key, text, problem))
                continue
            name, prompt = stored[key]
            text, changed = own_data.apply(text, prompt)
            owned += [{'key': key, 'local_id': local_id, 'set': what, 'at': at} for what in changed]
            company = claim_check.own_site(prompt)[0] or name
            text, changes = completeness.apply(text, prompt, company)
            completed += [{'key': key, 'local_id': local_id, **change, 'at': at} for change in changes]
            # Summary sentences' source phrases named as their citations are (claim_check.named_sources).
            text, renamed = claim_check.named_sources(text, prompt, name)
            named += [{'key': key, 'local_id': local_id, 'from': old, 'to': new, 'at': at} for old, new in renamed]
            out.append((key, text, problem))
        claim_check.OUT.mkdir(exist_ok=True)
        for log, entries in (('own_data.jsonl', owned), ('completeness.jsonl', completed), ('named_sources.jsonl', named)):
            if entries:
                with (claim_check.OUT / log).open('a') as handle:
                    handle.writelines(json.dumps(entry, ensure_ascii=False) + '\n' for entry in entries)
        self.stats['set from own data and filings'] += len(owned)
        self.stats['raised by the completeness rules'] += len(completed)
        if owned or completed:
            self.log(f'{local_id}: own data and filings set {len(owned)} answer(s); the completeness rules raised {len(completed)} '
                     + (f"({', '.join(sorted({c['kind'] for c in completed}))})" if completed else '') + '.')
        return out

    def uncite_not_found_lines(self, rows):
        """Summary lines that only say what our search didn't find, without the citations the model gave them
        (claim_check.uncite_not_found): as cited, they fail as denials; as plain lines, the summary rules allow them."""
        out = []
        for key, text, problem in rows:
            if text:
                text, changed = claim_check.uncite_not_found(text)
                self.stats['not-found lines uncited'] += len(changed)
            out.append((key, text, problem))
        return out

    def apply_own_words(self, local_id, rows):
        """Summaries in the model's own words (claim_check.copying; the owner's condition, 2026-10-03, for using search
        snippets: "make sure our llm isn't quoting pages directly & is summarizing + linking back to the original sources").
        A summary with a sentence that copies COPIED_WORDS or more words in a row from an evidence item is written again,
        live, by SUMMARY_REWRITE_MODEL, keeping its facts and citations; the rewrite is kept only when it copies nothing,
        keeps every citation and isn't much shorter, else the copying sentences are dropped. Logged to
        claim_checks/own_words.jsonl."""
        stored = {key: (name, prompt) for key, name, prompt in self.db.execute(
            'SELECT key, employer_name, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,))}
        out, log = [], []
        at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
        for key, text, problem in rows:
            found = claim_check.copying(text, stored[key][1]) if text and key in stored else {}
            if not found:
                out.append((key, text, problem))
                continue
            name, prompt = stored[key]
            data = json.loads(text)
            evidence_count = max(claim_check.evidence_items(prompt), default=0)
            for score, copied in found.items():
                part, field = claim_check.ANSWER_SUMMARIES[score]
                before = (data.get(part) or {}).get(field, '')
                row = {'key': key, 'local_id': local_id, 'score': score, 'copied': copied, 'at': at}
                rewritten = ''
                try:
                    reply = ea.ask(self.client, SUMMARY_REWRITE_MODEL, claim_check.own_words_request(name, score, before, copied), None, False,
                                   response_schema=scorecard.EXPAND_SCHEMA, temperature=0)
                    with REWRITE_LOCK:
                        self.spent['summary rewrites'] += ea.call_cost({**reply, 'model': SUMMARY_REWRITE_MODEL}) or 0
                    rewritten = scorecard.clean_citations(json.loads(reply['text'], strict=False)['summary'], evidence_count)
                except Exception as error:  # noqa: BLE001  (the copying sentences are dropped instead)
                    row['error'] = str(error)[:300]
                cited = lambda t: {int(n) for group in claim_check.CITATION.findall(t) for n in group.split(',')}
                fine = (rewritten and not claim_check.copying({part: {field: rewritten}}, prompt)
                        and cited(before) <= cited(rewritten) and scorecard.word_count(rewritten) >= 0.7 * scorecard.word_count(before))
                after = rewritten if fine else claim_check.without_copying(before, prompt)
                data.setdefault(part, {})[field] = after
                row.update({'rewritten': rewritten, 'kept': 'rewrite' if fine else 'dropped the copying sentences', 'summary': after})
                log.append(row)
                self.stats['summaries put in own words'] += 1
            out.append((key, json.dumps(data, ensure_ascii=False), problem))
        if log:
            claim_check.OUT.mkdir(exist_ok=True)
            with (claim_check.OUT / 'own_words.jsonl').open('a') as handle:
                handle.writelines(json.dumps(entry, ensure_ascii=False) + '\n' for entry in log)
            self.log(f'{local_id}: {len(log)} summary(ies) copied their sources\' words: written again '
                     f"({sum(r['kept'] == 'rewrite' for r in log)} kept, the rest without the copying sentences).")
        return out

    def rewrite_cut_summaries(self, local_id, key, name, prompt, answer, cut):
        """The answer with each summary the check cut too far (claim_check.cut_too_far) written again, live, from the same
        evidence by SUMMARY_REWRITE_MODEL. The new sentences are checked as the first ones were (those their evidence doesn't
        back are dropped), and the new text is kept only when it comes out longer than the cut one. Each rewrite is logged to
        claim_checks/rewrites.jsonl."""
        evidence = claim_check.evidence_items(prompt)
        cache_path = claim_check.OUT / 'verdicts.jsonl'
        claim_check.OUT.mkdir(exist_ok=True)
        cache = claim_check.load_cache(cache_path)
        data, rows = json.loads(answer), []
        for score, (_, after, removed) in cut.items():
            row = {'key': key, 'local_id': local_id, 'score': score, 'cut': after, 'removed': [claim['claim'] for claim in removed],
                   'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
            rows.append(row)
            try:
                reply = ea.ask(self.client, SUMMARY_REWRITE_MODEL, claim_check.rewrite_request(name, score, after, removed, prompt, answer), None, False,
                               response_schema=scorecard.EXPAND_SCHEMA, temperature=0)
                with REWRITE_LOCK:
                    self.spent['summary rewrites'] += ea.call_cost({**reply, 'model': SUMMARY_REWRITE_MODEL}) or 0
                text = scorecard.clean_citations(json.loads(reply['text'], strict=False)['summary'], max(evidence, default=0))
            except Exception as error:  # noqa: BLE001  (the cut summary stays)
                row['error'] = str(error)[:300]
                continue
            claims = claim_check.pay_attribution(claim_check.summary_claims(score, text, thorough=True), {score: text}, evidence)
            # The rules needing no model too (2026-10-04: a rewrite brought back, as "another former employee asserted", a
            # point cut for citing a single review): a sentence failing one goes without a model call.
            claims = claim_check.rule_checks(claims, {score: text}, evidence, {}, claim_check.own_site(prompt))
            for claim in claims:
                if any(n in evidence for n in claim['cited']) and not claim.get('verdict'):
                    fresh = claim_check.verification_request(name, claim, evidence)[0] not in cache
                    claim['verdict'] = claim_check.verify(self.client, name, claim, evidence, cache, cache_path)
                    with REWRITE_LOCK:
                        self.spent['summary checks'] += (claim['verdict'].get('cost') or 0) if fresh else 0
            failing = [claim['claim'] for claim in claims if claim_check.failed(claim)]
            # What the research didn't find cites nothing, so no source can check it: a new sentence denying one of the
            # answer's own findings goes too ("no enforcement actions" beside a minor fine).
            uncited = [s for s in claim_check.sentences(text) if s not in claim_check.sentences(after) and not claim_check.CITATION.search(s)]
            try:
                denied, cost = claim_check.denials(self.client, uncited, claim_check.findings(answer, prompt))
            except Exception as error:  # noqa: BLE001  (unchecked: the new uncited sentences go, to be safe)
                denied, cost = uncited, 0.0
                row['denial check'] = str(error)[:200]
            with REWRITE_LOCK:
                self.spent['summary checks'] += cost
            failing += [sentence for sentence in denied if sentence not in failing]
            for sentence in failing:
                text = ' '.join(text.replace(sentence, '').split())
            longer = scorecard.word_count(text) > scorecard.word_count(after)
            part, field = claim_check.ANSWER_SUMMARIES[score]
            data.setdefault(part, {})[field] = text if longer else after
            row.update({'rewritten': text, 'dropped again': failing, 'denied': denied, 'kept': 'rewrite' if longer else 'cut'})
            with REWRITE_LOCK:
                self.stats['summaries rewritten'] += longer
        with REWRITE_LOCK, (claim_check.OUT / 'rewrites.jsonl').open('a') as log:
            log.writelines(json.dumps(row, ensure_ascii=False) + '\n' for row in rows)
        written = [row['score'] for row in rows if row.get('kept') == 'rewrite']
        self.log(f"  {name}: {', '.join(cut)} summary cut too far by the check; written again: {', '.join(written) or 'none kept'}")
        return json.dumps(data, ensure_ascii=False)

    def send_check_job(self, task, model, lines, context):
        """One job of check requests, recorded before it's sent (as send_prepared does) with what each request is for in
        its .context.json, so a run that stops can collect it later. Returns its local id."""
        local_id = new_local_id(task)
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        source = JOBS_DIR / f'{local_id}.requests.jsonl'
        source.write_text(''.join(line + '\n' for line in lines), encoding='utf-8')
        (JOBS_DIR / f'{local_id}.context.json').write_text(json.dumps(context, ensure_ascii=False), encoding='utf-8')
        with self.db:
            self.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms)
                               VALUES (?, NULL, ?, ?, ?, 'SENDING', ?)""", (local_id, task, model, len(lines), now_ms()))
        job = self.submit(local_id, source, model)
        self.log(f'Sent {local_id}: {len(lines)} {task} request(s) for held answers to {model} as {job.name}')
        return local_id

    def collect_checks(self, local_id, task, job):
        """A finished check job's answers into the review rows of the held answers it checked (a claim's verdict also
        into claim_checks/verdicts.jsonl). A job that ended without results leaves its claims 'unchecked', or its answers
        without a second opinion; the review report says so."""
        context = json.loads((JOBS_DIR / f'{local_id}.context.json').read_text())
        model = self.db.execute('SELECT model FROM ai_batch_jobs WHERE local_id = ?', (local_id,)).fetchone()[0]
        prices = ea.PRICES.get(model) or {'input': 0, 'output': 0}
        results, prompt_tokens, output_tokens, problem = {}, 0, 0, None
        if job.dest and job.dest.file_name:
            raw = self.client.files.download(file=job.dest.file_name)
            (JOBS_DIR / f'{local_id}.results.jsonl').write_bytes(raw)
            for line in raw.decode('utf-8').splitlines():
                if not line.strip():
                    continue
                result = json.loads(line)
                response = result.get('response') or {}
                usage = response.get('usageMetadata') or {}
                tokens_in = usage.get('promptTokenCount') or 0
                tokens_out = (usage.get('candidatesTokenCount') or 0) + (usage.get('thoughtsTokenCount') or 0)
                prompt_tokens += tokens_in
                output_tokens += tokens_out
                # The Batch API's price is half the live one.
                results[result.get('key')] = (answer_text(response), (tokens_in * prices['input'] + tokens_out * prices['output']) / 1e6 / 2)
        else:   # failed, cancelled or expired
            problem = str(getattr(job, 'error', None) or state_name(job))
            self.log(f'{local_id} ended {state_name(job)}: {problem}')
        cost = sum(c for _, c in results.values())
        if task in ('claim-check', 'summary-check'):
            self.spent['claim checks' if task == 'claim-check' else 'summary checks'] += cost
            claim_check.OUT.mkdir(exist_ok=True)
            cache_path = claim_check.OUT / 'verdicts.jsonl'
            cache = claim_check.load_cache(cache_path)
            employers, costs = context['employers'], Counter()
            for request_key, where in context['requests'].items():
                text, call_cost = results.get(request_key, ('', 0.0))
                costs[where['employer']] += call_cost
                try:
                    verdict = claim_check.settle_legal(employers[where['employer']][where['index']],
                                                       {**json.loads(text, strict=False), 'cost': round(call_cost, 6)})
                    claim_check.remember(cache, cache_path, where['cache_key'], verdict)
                except (TypeError, ValueError):
                    verdict = {'verdict': 'unchecked', 'reason': f'the check failed ({problem or "no readable answer"})', 'quote': ''}
                employers[where['employer']][where['index']]['verdict'] = verdict
            if task == 'claim-check':
                self.save_claims(context['parent'], employers, costs)
            else:
                self.finish_summaries(context['parent'], employers)
        elif task == 'matter-list':
            self.spent['matter lists'] += cost
            with self.db:
                for key in context['keys']:
                    text, call_cost = results.get(key, ('', 0.0))
                    try:
                        matters = json.loads(text, strict=False).get('matters') if text else None
                    except ValueError:
                        matters = None
                    if matters is not None:
                        self.db.execute('UPDATE ai_batch_review SET matters_json = ?, cost = COALESCE(cost, 0) + ? WHERE local_id = ? AND key = ?',
                                        (json.dumps(matters, ensure_ascii=False), call_cost, context['parent'], key))
        else:
            self.spent['second opinions'] += cost
            parent = context['parent']
            stored = {key: (answer, prompt) for key, answer, prompt in
                      self.db.execute('SELECT key, answer, prompt FROM ai_batch_items WHERE local_id = ?', (parent,))}
            with self.db:
                for key in context['keys']:
                    opinion, call_cost = results.get(key, ('', 0.0))
                    answer, prompt = stored.get(key, (None, ''))
                    differ = disagreements(answer, opinion, prompt) if opinion and answer else []
                    if opinion:
                        self.opinion_differences.append(len(differ))
                    self.db.execute('UPDATE ai_batch_review SET second_opinion = ?, disagreements_json = ?, cost = COALESCE(cost, 0) + ? WHERE local_id = ? AND key = ?',
                                    (opinion, json.dumps(differ), call_cost, parent, key))
            self.ready(parent)
        with self.db:
            self.db.execute('UPDATE ai_batch_jobs SET collected = 1, finished_at_ms = ?, prompt_tokens = ?, output_tokens = ? WHERE local_id = ?',
                            (now_ms(), prompt_tokens, output_tokens, local_id))
        self.log(f'{local_id}: {len(results)} {task} answer(s) collected; ${cost:.3f}.')
        if task == 'matter-list':   # the answers that waited for their matter list (9.2.9), now it's collected
            self.ready(context['parent'])

    def save_claims(self, local_id, employers, costs):
        """Held answers' checked claims ({key: [claims with verdicts]}) into their review rows, as the report reads them."""
        with self.db:
            for key, claims in employers.items():
                flat = [{k: claim.get(k) for k in ('kind', 'score', 'key', 'severity', 'mode', 'claim', 'cited', 'flags', 'lower_to')}
                        | {'verdict': (claim.get('verdict') or {}).get('verdict'), 'reason': (claim.get('verdict') or {}).get('reason'),
                           'quote': (claim.get('verdict') or {}).get('quote')}
                        | ({k: (claim.get('verdict') or {}).get(k) for k in ('accused', 'gravity')} if 'gravity' in (claim.get('verdict') or {}) else {})
                        for claim in claims]
                self.db.execute('UPDATE ai_batch_review SET claims_json = ?, cost = COALESCE(cost, 0) + ? WHERE local_id = ? AND key = ?',
                                (json.dumps(flat), costs.get(key, 0.0), local_id, key))
                # The seriousness of its most serious legal matter, from that matter's check, kept with the held answer.
                gravity = claim_check.legal_gravity(flat)
                held = self.db.execute('SELECT answer FROM ai_batch_items WHERE local_id = ? AND key = ?', (local_id, key)).fetchone() if gravity else None
                if held and held[0]:
                    self.db.execute('UPDATE ai_batch_items SET answer = ? WHERE local_id = ? AND key = ?',
                                    (claim_check.with_gravity(held[0], gravity), local_id, key))
                self.large_failures.append(sum(1 for claim in claims if claim_fails(claim)))
        self.ready(local_id)

    def ready(self, local_id):
        """Held answers of job local_id whose claims and second opinion are both in: 'held', ready for review. Those the
        negative-findings gate held are published now at what both models find (negative_gate.consensus), unless a person
        has to settle one of their findings."""
        ready = [key for (key,) in self.db.execute("""SELECT key FROM ai_batch_review WHERE local_id = ? AND status = 'checking'
                                                      AND claims_json IS NOT NULL AND second_opinion IS NOT NULL""", (local_id,))]
        # And its matter list, while this run's job for it is still out (9.2.9): the gate reads it for a death or abuse the
        # answer left uncited. A list that came back empty or failed doesn't wait (its job is collected), nor does one a
        # stopped run left behind (resend_stuck_checks sends only the claims and second opinions again).
        listing = set()
        pending = [job for job in self.checks if isinstance(job, str)]
        for (job,) in self.db.execute(f"""SELECT local_id FROM ai_batch_jobs WHERE task = 'matter-list' AND collected = 0
                                          AND local_id IN ({','.join('?' * len(pending))})""", pending) if pending else []:
            try:
                context = json.loads((JOBS_DIR / f'{job}.context.json').read_text())
            except (OSError, ValueError):
                continue
            if context.get('parent') == local_id:
                listing |= set(context.get('keys') or [])
        ready = [key for key in ready if key not in listing]
        # An answer whose checks were spared because it hides its employer (live_site), and none of whose reasons held: the
        # employer stays on the live site, so the rest of its claims are checked now, before it is read or published.
        again = []
        for key in ready:
            size_json, claims_json = self.db.execute('SELECT size_json, claims_json FROM ai_batch_review WHERE local_id = ? AND key = ?',
                                                     (local_id, key)).fetchone()
            claims = json.loads(claims_json or '[]')
            if not any(claim.get('verdict') == live_site.SKIPPED for claim in claims):
                continue
            reasons = [claim for claim in claims if claim.get('kind') == 'answer' and claim.get('verdict') not in (live_site.SKIPPED, None)
                       and (claim.get('score'), str(claim.get('key') or '').partition(':')[0]) in {(p, k) for p, k, _ in live_site.HIDE_RULES}]
            if reasons and not all(claim_fails(claim) for claim in reasons):
                continue
            again.append(key)
            with self.db:
                self.db.execute('UPDATE ai_batch_review SET claims_json = NULL, size_json = ? WHERE local_id = ? AND key = ?',
                                (json.dumps({**(json.loads(size_json or '{}') or {}), 'full_check': True}), local_id, key))
        if again:
            self.log(f'{local_id}: {len(again)} answer(s) no longer hide their employer once checked: checking the rest of their claims.')
            self.send_checks(local_id, again, ('claims',))
        ready = [key for key in ready if key not in again]
        with self.db:
            self.db.execute(f"""UPDATE ai_batch_review SET status = 'held' WHERE local_id = ? AND key IN ({','.join('?' * len(ready))})""",
                            (local_id, *ready))
        released = self.settle_negative(local_id, ready) if ready else 0
        if len(ready) > released:
            self.log(f'{local_id}: {len(ready) - released} answer(s) ready for review. Review them: python3 python/ai_batch.py review')

    def settle_negative(self, local_id, keys):
        """The negative-findings gate's answers among keys, once checked: each published at what both models find, its note
        saying what changed, or left held with the gate's reasons recorded for the review. Returns how many were published."""
        rows = self.db.execute(f"""SELECT r.task, r.key, r.employer_name, r.size_json, r.claims_json, r.second_opinion, r.matters_json, i.answer, i.prompt
                                    FROM ai_batch_review r JOIN ai_batch_items i ON i.local_id = r.local_id AND i.task = r.task AND i.key = r.key
                                    WHERE r.local_id = ? AND r.status = 'held' AND r.key IN ({','.join('?' * len(keys))})""", (local_id, *keys)).fetchall()
        released = 0
        for task, key, name, size_json, claims_json, second, matters_json, answer, prompt in rows:
            size = json.loads(size_json or '{}') or {}
            if size.get('gate') != 'negative' or not answer:
                continue
            new, changes, hold = negative_gate.consensus(answer, json.loads(claims_json or '[]'), second, prompt, name)
            # A death or abuse in its evidence that its legal answer doesn't name, which would hide the employer if it did
            # (9.2.9): a person settles which matter is the most serious, as for a grave finding.
            if matters_json and not live_site.server_red_flags(new, prompt):
                hold += [f"an uncited matter alleging a death or abuse would hide it if named: {matter.get('what', '')[:160]} {matter.get('items')}"
                         for matter in uncited_grave_matters(new, prompt, json.loads(matters_json))]
            if hold:
                with self.db:
                    self.db.execute('UPDATE ai_batch_review SET size_json = ? WHERE local_id = ? AND task = ? AND key = ?',
                                    (json.dumps({**size, 'held_because': hold, 'proposed': changes}), local_id, task, key))
                self.stats['negative-findings gate: held for review'] += 1
                continue
            data = json.loads(new)
            kept = {score: (data.get(part) or {}).get(field, '') for score, (part, field) in claim_check.ANSWER_SUMMARIES.items()}
            removed = [{'kind': 'summary', 'score': c['score'], 'claim': c['claim'].strip()} for c in json.loads(claims_json or '[]')
                       if c.get('kind') == 'summary' and c.get('claim') and c['claim'].strip() not in kept.get(c.get('score'), '')]
            cut = claim_check.cut_too_far(answer, new, removed)
            if cut:
                new = self.rewrite_cut_summaries(local_id, key, name, prompt, new, cut)
            new = claim_check.named_sources(new, prompt, name)[0]
            note = ('Published by the negative-findings gate: ' + ('; '.join(changes) if changes else
                    'every finding against it given by both models and none failed by the claim check') + '.')
            with self.db:
                self.db.execute('UPDATE ai_batch_items SET answer = ?, applied_at_ms = NULL WHERE local_id = ? AND task = ? AND key = ? AND applied_at_ms = ?',
                                (new, local_id, task, key, HELD))
                self.db.execute("UPDATE ai_batch_review SET status = 'released', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = ? AND key = ?",
                                (now_ms(), note[:4000], local_id, task, key))
            released += 1
            self.stats['negative-findings gate: published'] += 1
        if released:
            self.log(f'{local_id}: {released} answer(s) published by the negative-findings gate (both models agree on every finding against them).')
        return released

    def finish_checks(self):
        """Waits for the check jobs and re-asks this run sent and collects each as it finishes."""
        self.collect_as_finished([])

    def resend_stuck_checks(self):
        """Held answers still 'checking' with no check job left to collect (one that never reached Google, or a stop
        before it was sent): their missing checks sent again. Call when every check job has been collected."""
        stuck = self.db.execute("SELECT local_id, key, claims_json IS NULL, second_opinion IS NULL FROM ai_batch_review WHERE status = 'checking'").fetchall()
        missing = {}
        for local_id, key, no_claims, no_opinion in stuck:
            for part, absent in (('claims', no_claims), ('opinion', no_opinion)):
                if absent:
                    missing.setdefault((local_id, part), set()).add(key)
        for (local_id, part), keys in missing.items():
            self.log(f'{local_id}: {len(keys)} held answer(s) without their {part} check: sending it again.')
            self.send_checks(local_id, keys, (part,))
        waiting = {}
        for local_id, key in self.db.execute(f'SELECT local_id, key FROM ai_batch_items WHERE applied_at_ms = {CHECKING}'):
            waiting.setdefault(local_id, set()).add(key)
        for local_id, keys in waiting.items():
            self.log(f'{local_id}: {len(keys)} answer(s) still waiting for their summary check: sending it again.')
            self.send_summary_checks(local_id, keys)
        self.finish_checks()


# ── Pieces shared with the commands ─────────────────────────────────────────────────────────────
def now_ms():
    return int(time.time() * 1000)


# EmployerNameAlias.ts's canonicalEmployerName: case, accents, punctuation, a leading "The" and trailing legal forms or
# "Careers"/"Jobs" folded away; under 4 characters is too ambiguous to match.
LEGAL_FORM_WORDS = {'inc', 'incorporated', 'llc', 'ltd', 'limited', 'plc', 'corp', 'corporation', 'co', 'company', 'gmbh', 'mbh', 'ag', 'se',
                    'kg', 'kgaa', 'sa', 'sas', 'sarl', 'srl', 'spa', 'bv', 'nv', 'oy', 'oyj', 'ab', 'pty', 'pte', 'lp', 'llp', 'pc', 'ug', 'sl', 'sau'}


_ALIASES = None


def _curated_aliases():
    """server/data/employer-aliases.txt: ({alias: target}, {kept-apart names}) in folded form (mirrors EmployerNameAlias.ts)."""
    global _ALIASES
    if _ALIASES is None:
        alias, keep = {}, set()
        f = Path(__file__).resolve().parent.parent / 'server' / 'data' / 'employer-aliases.txt'
        if f.exists():
            for raw in f.read_text().splitlines():
                line = raw.split('#')[0].strip()
                if line.startswith('keep:'):
                    keep.add(line[5:].strip())
                elif '=' in line:
                    a, b = [x.strip() for x in line.split('=', 1)]
                    alias[a] = b
        _ALIASES = (alias, keep)
    return _ALIASES


def canonical_name(name):
    import unicodedata
    text = unicodedata.normalize('NFKD', str(name or ''))
    text = ''.join(ch for ch in text if not unicodedata.combining(ch)).lower().replace('&', ' and ')
    words = re.sub(r'[^a-z0-9]+', ' ', text).split()
    alias, keep = _curated_aliases()
    if len(words) > 1 and words[0] == 'the' and ' '.join(words) not in keep:
        words.pop(0)
    while len(words) > 1:
        if words[-1] in LEGAL_FORM_WORDS or words[-1] in ('careers', 'jobs', 'hiring'):
            words.pop()
        elif words[-1] == 'and' and len(words) > 2 and words[-2] in LEGAL_FORM_WORDS:
            words.pop()
        else:
            break
    canonical = ' '.join(words)
    canonical = alias.get(canonical, canonical)
    return canonical if len(canonical) >= 4 else ''


def unit_cost(task, key, large, asks=1):
    if task != 'company-ai':
        return COST_CLASSIFICATION
    # The tier call (8.35.0): about 28% of a main prompt's tokens, asked once; scorecard v11's impact call (IMPACT_SHARE) too.
    return (COST_LARGE if key in large else COST_STANDARD) * (max(1, asks) + (TIER_SHARE if TIER_CALL else 0) + (IMPACT_SHARE if IMPACT_CALL else 0))


# A queued request's "key" field as the server writes it (JSON.stringify: no spaces, quotes inside strings escaped), found in
# a raw queue line without parsing it; the parsed line's own key decides.
QUEUE_KEY_FIELD = re.compile(rb'(?<!\\)"key"\s*:\s*("(?:[^"\\]|\\.)*")')
QUEUE_LIGHT_FIELDS = ('task', 'key', 'promptVersion', 'asked', 'employerName')


def request_id(request):
    return (request['task'], request['key'], request['promptVersion'])


def new_local_id(task):
    return f"jsfg-{task}-{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"


def state_name(job):
    return getattr(job.state, 'name', str(job.state))


def transient(error):
    """Whether polling a job failed on a dropped connection or a server error at Google, worth asking again; never a 4xx
    (a 402 stops the run). 2026-10-05: a ConnectTimeout asking one job's state ended a run with four jobs left at Google."""
    import httpx
    from google.genai import errors
    return isinstance(error, (httpx.TransportError, errors.ServerError))


def request_line(request, config, prompt):
    body = {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}]}
    if config.get('systemInstruction'):
        body['systemInstruction'] = {'parts': [{'text': config['systemInstruction']}]}
    if config.get('googleSearch'):
        body['tools'] = [{'google_search': {}}]
    elif config.get('responseSchema'):
        # JSON mode: valid JSON of the server's schema (with an "identified" answer). Not possible with Google Search.
        body['generationConfig'] = {'responseMimeType': 'application/json', 'responseSchema': config['responseSchema']}
    if config.get('temperature') is not None:
        body.setdefault('generationConfig', {})['temperature'] = config['temperature']
    return json.dumps({'key': request['key'], 'request': body}, ensure_ascii=False)


def main_prompt(prompt):
    """The main call's prompt: the stored prompt without the tier call's search (8.35.0) and the impact call's (v11)."""
    prompt = top_tiers.main_prompt(prompt) if TIER_CALL else prompt
    return impact_call.main_prompt(prompt) if IMPACT_CALL else prompt


def impact_line(key, config, prompt):
    """v11's impact call for a stored prompt (impact_call.prompt): its role details and the sections it reads."""
    impact_config = {'systemInstruction': config.get('systemInstruction'), 'responseSchema': impact_call.schema(IMPACT_SUMMARY),
                     'temperature': config.get('temperature', 0)}
    return request_line({'key': f'{key}{IMPACT_MARK}'}, impact_config,
                        impact_call.prompt(prompt, ROLE_BLOCK.search(prompt).group(0), summary=IMPACT_SUMMARY))


def tier_line(key, config, prompt):
    """The tier call for a stored prompt (top_tiers.prompt): its role details, identity, records and strengths sections."""
    tier_config = {'systemInstruction': config.get('systemInstruction'), 'responseSchema': top_tiers.schema(), 'temperature': config.get('temperature', 0)}
    return request_line({'key': f'{key}{TIER_MARK}'}, tier_config, top_tiers.prompt(prompt, ROLE_BLOCK.search(prompt).group(0)))


def answer_text(response):
    candidates = response.get('candidates') or []
    parts = ((candidates[0] if candidates else {}).get('content') or {}).get('parts') or []
    return '\n'.join(part.get('text', '') for part in parts if not part.get('thought')).strip()


EMPLOYEE_COUNT = own_data.EMPLOYEE_COUNT


def filing_employees(measured):
    """The largest headcount our own filings data states for the employer (an SEC annual report's, a 990's estimate, the
    Charity Commission's): 0 when none."""
    best = 0
    for fact in (measured or {}).get('filings') or []:
        if fact.get('kind') == 'size':
            match = own_data.SIZE_ITEM.search(fact.get('text') or '')
            if match:
                best = max(best, int(match.group(1).replace(',', '')))
    return best


stated_employees = own_data.stated_employees


def identified(answer_text):
    """Whether an answer says it could tell which employer it is (unparseable answers count as identified: the server
    reports those)."""
    try:
        return json.loads(answer_text).get('identified', True) is not False
    except (TypeError, ValueError, AttributeError):
        return True


def claim_fails(claim):
    """A checked claim the review has to settle: it fails by the check's own rules (claim_check.failed: a routine answer
    only when the evidence contradicts it), or its check failed. claim['verdict'] is the check's answer, or its word."""
    verdict = claim.get('verdict')
    word = verdict.get('verdict') if isinstance(verdict, dict) else verdict
    return word == 'unchecked' or claim_check.failed({**claim, 'verdict': {'verdict': word}})


def health_report(run, label):
    """What a run's answers came to, flagged when a measure is past its limit (HEALTH_LIMITS) or half again its median over
    the last 10 runs. Written to server/cache/ai_batch/health/<time>-<label>.json and printed; returns the record."""
    s = run.stats
    share = lambda part, whole: round(part / whole, 4) if whole >= 20 else None   # too few to judge
    median = lambda values: float(statistics.median(values)) if len(values) >= 5 else None
    metrics = {
        'employers answered': len(run.answered),
        'failed requests': share(s['failed'], len(run.answered) + s['failed']),
        'not identified': share(len(run.unidentified), len(run.answered)),
        'asked again after the claim check': share(s['asked again'], s['checked']),
        'claims dropped per answer (second attempt)': share(s['claims dropped'], s['checked']),
        'summary sentences dropped': share(s['summary sentences dropped'], s['summary sentences checked']),
        'large: failing claims (median)': median(run.large_failures),
        'large: second-opinion differences (median)': median(run.opinion_differences),
        'cost per employer': round(sum(run.spent.values()) / len(run.answered), 4) if run.answered else None,
        'cost against the estimate': round(sum(run.spent.values()) / sum(COST_LARGE if key in run.large else COST_STANDARD for key in run.answered), 2)
                                     if run.answered else None,
    }
    def shown(name, value):
        if name == 'cost against the estimate':
            return f'{value:.2f}x'
        if name.startswith('cost'):
            return f'${value:.3f}'
        return f'{value:g}' if name.startswith(('large', 'employers', 'claims dropped')) else f'{value:.1%}'
    past = []
    if HEALTH_DIR.exists():
        for path in sorted(HEALTH_DIR.glob('*.json'))[-10:]:
            try:
                past.append(json.loads(path.read_text())['metrics'])
            except (ValueError, KeyError):
                continue
    flags = []
    for name, limit in HEALTH_LIMITS.items():
        value = metrics.get(name)
        if value is None:
            continue
        earlier = [m[name] for m in past if m.get(name) is not None]
        usual = statistics.median(earlier) if len(earlier) >= 3 else None
        if value > limit:
            flags.append(f'{name}: {shown(name, value)} (limit {shown(name, limit)})')
        elif usual and value > 1.5 * usual and value - usual >= HEALTH_JUMP_FLOOR.get(name, 0.05):
            flags.append(f'{name}: {shown(name, value)}, up from a usual {shown(name, usual)}')
    record = {'label': label, 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'metrics': metrics,
              'spent': {k: round(v, 4) for k, v in run.spent.items()}, 'flags': flags}
    HEALTH_DIR.mkdir(parents=True, exist_ok=True)
    (HEALTH_DIR / f'{datetime.datetime.now():%Y%m%d-%H%M%S-%f}-{label}.json').write_text(json.dumps(record, indent=1))
    print('Health: ' + '; '.join(f'{name} {shown(name, value)}' for name, value in metrics.items() if value is not None))
    print('\n'.join(f'  ⚠ {flag}' for flag in flags) if flags else '  Nothing out of the ordinary.')
    return record


def disagreements(primary_text, second_text, prompt):
    """The scorecard answers two answers to one prompt give differently, after the citation gate (as the server applies
    them): [{score, question, primary, primary_source, second, second_source}]."""
    try:
        primary, second = json.loads(primary_text), json.loads(second_text)
    except (TypeError, ValueError):
        return [{'score': '', 'question': 'parse', 'primary': 'ok', 'second': 'unreadable'}]
    gated = [gated_answers(json.dumps(answer), prompt) for answer in (primary, second)]
    out = []
    for score in ('audit', 'qualityOfLife', 'impact'):
        a, b = gated[0].get(score) or {}, gated[1].get(score) or {}
        for question in sorted({k for k in [*a, *b] if not k.endswith('_source') and not isinstance(a.get(k, b.get(k)), list)}):
            if a.get(question) != b.get(question):
                # A top tier on a main level that allows it: the second model was never asked the tiers (8.35.0).
                allowed = top_tiers.PRECONDITION.get(question, ())
                if isinstance(a.get(question), str) and a.get(question) in {name for name, _ in top_tiers.TIERS.get(question, [])} \
                        and (allowed is None or (isinstance(b.get(question), str) and b.get(question) in allowed)):
                    continue
                out.append({'score': score, 'question': question, 'primary': a.get(question), 'primary_source': a.get(f'{question}_source'),
                            'second': b.get(question), 'second_source': b.get(f'{question}_source')})
    return out


# ── Commands ────────────────────────────────────────────────────────────────────────────────────
def status(run=None):
    run = run or Run(large=False)
    print(f'Pipeline {pipeline_version.FULL}; answers by the version that wrote them: '
          + ', '.join(f'{version or "before versions"} {n}' for version, n in run.db.execute(
              "SELECT pipeline_version, COUNT(*) FROM ai_batch_items WHERE task = 'company-ai' AND answer IS NOT NULL "
              'GROUP BY pipeline_version ORDER BY MAX(answered_at_ms) DESC')))
    manifest, queue = run.load_queue(light=True)
    print(f"Queued by the server ({manifest['writtenAt']}): {dict(Counter(r['task'] for r in queue))}")
    skip = run.unavailable()
    print(f"Not yet sent: {dict(Counter(r['task'] for r in queue if request_id(r) not in skip))}")
    for local_id, job_name, task, count, state, collected in run.db.execute(
            'SELECT local_id, job_name, task, request_count, state, collected FROM ai_batch_jobs ORDER BY created_at_ms DESC LIMIT 8'):
        print(f"  {local_id:44} {task:24} {count:5} {state:22} {'collected' if collected else 'running'}  {job_name or ''}")
    waiting, applied, unusable = run.db.execute("""
      SELECT SUM(answer IS NOT NULL AND applied_at_ms IS NULL), SUM(applied_at_ms > 0 AND apply_error IS NULL), SUM(apply_error IS NOT NULL)
      FROM ai_batch_items""").fetchone()
    # Held: waiting for a review (an answer re-asked in review stays held in ai_batch_items, but its review row says so).
    held = run.db.execute(f"""SELECT COUNT(*) FROM ai_batch_items i LEFT JOIN ai_batch_review r USING (local_id, task, key)
                              WHERE i.applied_at_ms = {HELD} AND COALESCE(r.status, 'held') = 'held'""").fetchone()[0]
    # A first answer the claim check sent back (asked again with a stricter prompt) or one discarded in review isn't a failure.
    retried, discarded, failed = run.db.execute("""
      SELECT SUM(error LIKE '{"note": "unsupported claims%'), SUM(error LIKE '{"note": "discarded in review%'),
             SUM(error NOT LIKE '{"note": "unsupported claims%' AND error NOT LIKE '{"note": "discarded in review%')
      FROM ai_batch_items WHERE error IS NOT NULL""").fetchone()
    checking = run.db.execute("SELECT COUNT(*) FROM ai_batch_review WHERE status = 'checking'").fetchone()[0]
    summaries = run.db.execute(f'SELECT COUNT(*) FROM ai_batch_items WHERE applied_at_ms = {CHECKING}').fetchone()[0]
    print(f'Answers waiting for the server: {waiting or 0} (and {summaries} waiting for their summary check); applied: {applied or 0}; '
          f'held for review: {held} (and {checking} waiting for their checks); unusable: {unusable or 0}; '
          f'asked again after the claim check: {retried or 0}; discarded in review: {discarded or 0}; failed at Google: {failed or 0}')


def resume(job_name='', run=None):
    run = run or Run()
    if job_name:
        row = run.db.execute('SELECT local_id FROM ai_batch_jobs WHERE job_name = ?', (job_name,)).fetchone()
        if not row:
            raise SystemExit(f'{job_name} is not a job this database sent.')
        run.wait_and_collect(row[0])
        run.finish_checks()
        return
    unfinished = [row[0] for row in run.db.execute("SELECT local_id FROM ai_batch_jobs WHERE collected = 0 AND state != 'NOT_SENT' ORDER BY created_at_ms")]
    print(f'{len(unfinished)} unfinished job(s).')
    run.collect_as_finished(unfinished)
    run.finish_checks()
    run.resend_stuck_checks()
    if unfinished:
        health_report(run, 'resume')


def check_name_clashes(run):
    """Before company AI is sent: the name-clash check (at most every NAME_CLASH_CHECK_HOURS), which stages new renames for
    a person to read (python/name_clashes.py). An employer with a staged rename is held back until it's applied or
    rejected: its queued request may be for a name about to be split. So is one the agency check staged
    (hold_back_agencies) until it's read."""
    import employer_names
    import name_clashes
    stamp = BATCH_DIR / 'name_clashes_checked_at.txt'
    last = float(stamp.read_text()) if stamp.exists() else 0.0
    if NAME_CLASH_CHECK_HOURS and time.time() - last > NAME_CLASH_CHECK_HOURS * 3600:
        name_clashes.update(log=print)
        stamp.write_text(str(time.time()))
    renames = {r['key'] for r in name_clashes.read_pending()}
    agencies = {r['key'] for r in employer_names.read_middlemen_pending()[0]}
    run.held_back = renames | agencies
    if renames:
        print(f'Holding back {len(renames)} employer(s) with a rename staged for review: python3 python/name_clashes.py pending')
    if agencies:
        print(f"Holding back {len(agencies)} employer(s) whose ads read like a staffing agency's: python3 python/employer_names.py agencies")


def hold_back_agencies(run, requests, stage=True):
    """The agency check (the user's ask, 2026-10-02): an employer about to be sent whose ads mostly say, as a recruiter's
    do, that it hires for a client, and that server/data/middlemen.txt doesn't list, is held back and staged for a person to
    read (python/employer_names.py flag_agencies). Its answer would score the agency, under a name its jobs may soon leave.
    Returns the requests to send."""
    import employer_names
    flagged = employer_names.flag_agencies({r['key']: r['employerName'] for r in requests}, stage=stage, log=run.log)
    run.held_back |= flagged
    return [r for r in requests if r['key'] not in flagged]


def link_rot_keys():
    """Employers whose AI summaries cite a page found dead or changed (the server's SummaryLinkCheck.ts, at each start;
    the owner's ask, 2026-10-04): their keys, oldest mark first. `send --link-rot` asks them again with fresh research,
    and a mark clears once the newer answer is saved."""
    cache = sqlite3.connect(f'file:{CACHE_DB}?mode=ro', uri=True, timeout=60)
    try:
        return [key for (key,) in cache.execute('SELECT employer_key FROM summary_rewrite_marks ORDER BY marked_at_ms')]
    except sqlite3.OperationalError:   # no table until the server's first check
        return []
    finally:
        cache.close()


def send(keys=(), send_all=False, tasks=('company-ai',), batch_size=200, jobs=1, max_spend=5.0, dry_run=False, wait_for_queue=0,
         model_override='', verify_claims=True, large_checks=True, name_clash_check=True, from_published=False, negative_gate_on=True,
         asks=1):
    """Sends up to `jobs` jobs of `batch_size` requests per task: only `keys` (employer keys), or the queue's next ones
    when send_all. Refuses to start without either, when none of the keys is queued (after waiting up to wait_for_queue
    seconds for the server to queue them), or when the estimated cost passes max_spend (it sends fewer instead).
    from_published: the keys are employers with published answers from before this runner (Run.published_requests)."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not send_all:
        raise SystemExit('Say which employers to send: --keys a,b,c (or --keys-file), or --all for the queue\'s next ones.')
    if from_published and (send_all or tasks != ['company-ai'] and tasks != ('company-ai',)):
        raise SystemExit('--from-published takes --keys, for company-ai only.')
    run = Run(keys=keys, model_override=model_override, verify_claims=verify_claims, large=large_checks, negative=negative_gate_on, asks=asks)
    if keys and not from_published:
        deadline = time.time() + wait_for_queue
        while True:
            _, queued = run.load_queue(keys=keys, light=True)
            skip = run.unavailable()
            waiting = {r['key'] for r in queued if r['key'] in keys and r['task'] in tasks and request_id(r) not in skip}
            if waiting or time.time() >= deadline:
                break
            print(f'{time.strftime("%H:%M:%S")} none of the {len(keys)} key(s) queued yet; waiting for the server...')
            time.sleep(60)
        if not waiting:
            raise SystemExit(f'None of the {len(keys)} key(s) is queued and unsent: nothing sent (an employer the server has an answer '
                             'for, or one already sent, isn\'t queued). Nothing else is sent in their place.')
        missing = keys - waiting
        print(f'{len(waiting)} of {len(keys)} key(s) queued' + (f'; not queued: {", ".join(sorted(missing)[:10])}' if missing else ''))
    if 'company-ai' in tasks and name_clash_check and not dry_run:
        check_name_clashes(run)

    manifest = run.load_manifest()
    plan, estimate = [], 0.0
    for task in tasks:
        requests = run.published_requests(keys)[:batch_size * jobs] if from_published else run.pick_requests(task, batch_size * jobs, hand_over=not dry_run)
        if task == 'company-ai' and name_clash_check:
            requests = hold_back_agencies(run, requests, stage=not dry_run)
        if not requests:
            print(f'No {task} requests waiting.')
            continue
        if task == 'company-ai' and large_checks:
            roles = run.open_roles([r['key'] for r in requests])
            for key, count in roles.items():
                if count >= LARGE_OPEN_ROLES:
                    run.large[key] = {'open_roles': count}
        kept = []
        for request in requests:
            if estimate + unit_cost(task, request['key'], run.large, run.asks) > max_spend:
                break
            kept.append(request)
            estimate += unit_cost(task, request['key'], run.large, run.asks)
        if len(kept) < len(requests):
            print(f'{task}: {len(requests) - len(kept)} request(s) left for a later run (--max-spend ${max_spend:.2f}).')
        plan.append((task, kept))
    large = sum(1 for _, kept in plan for r in kept if r['key'] in run.large)
    print(f"Plan: {', '.join(f'{len(kept)} {task}' for task, kept in plan) or 'nothing'}; {large} large employer(s) "
          f'(deep research, second opinion, every claim checked, held for review); estimated ${estimate:.2f} of ${max_spend:.2f}.')
    if dry_run:
        for task, kept in plan:
            for request in kept[:20]:
                print(f"  {task:24} {request['key'][:50]:50} {'LARGE ' + json.dumps(run.large[request['key']]) if request['key'] in run.large else ''}")
            if len(kept) > 20:
                print(f'  ... and {len(kept) - 20} more')
        print('Dry run: nothing sent.')
        return
    sent, committed = [], 0.0
    for task, kept in plan:
        config = manifest['tasks'][task]
        for start in range(0, len(kept), batch_size):
            chunk = kept[start:start + batch_size]
            prompts = run.research(chunk, config)
            # One whose search failed waits for a later job; so do the last ones when research found more large employers
            # (by their stated headcount) than the estimate allowed for.
            fitted = []
            for request in (r for r in chunk if r['key'] in prompts):
                cost = unit_cost(task, request['key'], run.large, run.asks)
                if committed + cost > max_spend:
                    break
                fitted.append(request)
                committed += cost
            if len(fitted) < len(chunk):
                print(f'{task}: {len(chunk) - len(fitted)} request(s) of this job left for a later run (search failures or --max-spend).')
            if fitted:
                sent.append(run.send_prepared(task, fitted, prompts, asks=run.asks))
    run.collect_as_finished(sent)
    run.finish_checks()
    store_claim_quotes(run, run.answered)
    print(f"Spent about ${sum(run.spent.values()):.2f}: " + ', '.join(f'{k} ${v:.3f}' for k, v in run.spent.items()))
    health_report(run, 'send')
    status(run)


# `--local-id ID` on release, fix, discard and reask (2026-10-17, a reviewer: Nordex Group held an older Gemini answer and a
# worker's hand answer at once, and every command acted on both, fix on the first): only that held answer of the key.
# 2026-10-30: kept per THREAD (threading.local), not a bare module global -- main() sets it once for the whole of one
# command; under the daemon's shared threads, a bare global would let one reviewer's command scope (or not scope) to the
# wrong local_id while a different, concurrent command on another thread is still running (found auditing this module for
# the same daemon safety work that fixed manual.py's CHUNK_ITEMS, hand_score.py's DERIVE_CHIPS_WHEN_ABSENT and
# search_first's SEARCH_HOOK).
ONLY_LOCAL_ID = None
_only_local_id_local = threading.local()


def _only_local_id():
    """ONLY_LOCAL_ID for the calling thread: the module default (None), unless main() set an override for this command."""
    return getattr(_only_local_id_local, 'value', ONLY_LOCAL_ID)


@contextlib.contextmanager
def _scoped_to_local_id(local_id):
    """Scopes held_rows()/release()/discard_rows() to LOCAL_ID for THIS THREAD ONLY, for the life of the block (main()'s
    own command dispatch); restores the thread's prior state after, even on an exception."""
    had_override = hasattr(_only_local_id_local, 'value')
    saved = getattr(_only_local_id_local, 'value', None)
    _only_local_id_local.value = local_id
    try:
        yield
    finally:
        if had_override:
            _only_local_id_local.value = saved
        else:
            del _only_local_id_local.value


def held_rows(db, keys=None):
    """The held answers (all, or those of KEYS). 2026-10-31: the key and local-id filters are in the query. It used to read every
    held row (~2,400 answers with their evidence prompts, 3.3 s) and drop the unwanted ones in Python, once per `review KEY`,
    `fix` and `release` call of every reviewer."""
    sql = """SELECT r.local_id, r.task, r.key, r.employer_name, r.held_at_ms, r.size_json, r.second_opinion, r.disagreements_json,
                    r.claims_json, i.answer, i.prompt
             FROM ai_batch_review r JOIN ai_batch_items i ON i.local_id = r.local_id AND i.task = r.task AND i.key = r.key
             WHERE r.status = 'held'"""
    params = []
    wanted = list(keys) if keys else []
    if wanted and len(wanted) <= 400:
        sql += ' AND r.key IN (%s)' % ','.join('?' * len(wanted))
        params += wanted
    lid = _only_local_id()
    if lid is not None:
        sql += ' AND r.local_id = ?'
        params.append(lid)
    rows = db.execute(sql + ' ORDER BY r.held_at_ms', params).fetchall()
    return [row for row in rows if (not keys or row[2] in keys) and (lid is None or row[0] == lid)]


def unhidden(db=None):
    """Live answers whose claims the check skipped because they hid the employer (live_site), and that no longer hide on a
    red flag: those claims were never checked, so each needs a full read (`reopen`, read, `release`). Read-only. A change
    to the hide rules can bring them back (2026-10-08: 9.2.2-9.2.4 brought back eight, three of which hid again on their
    own record when read: Grupo Mateus, Natera, Novolex). Returns [(key, name, skipped claims)]."""
    db = db or sqlite3.connect(f'file:{CACHE_DB}?mode=ro', uri=True, timeout=60)
    live = published_answers(db)
    out = []
    # A reviewer who read it in full says so in the release note ("Read in full", "Read all 32 checked claims", "...my full
    # read", "Read every summary sentence and answer against its item"): its claims were checked.
    for key, claims_json, local_id in db.execute("SELECT key, claims_json, local_id FROM ai_batch_review WHERE status = 'released' "
                                                 "AND claims_json LIKE '%skipped%' AND lower(coalesce(note, '')) NOT LIKE '%read in full%' "
                                                 "AND lower(coalesce(note, '')) NOT LIKE '%full read%' AND lower(coalesce(note, '')) NOT LIKE '%read all %' "
                                                 "AND lower(coalesce(note, '')) NOT LIKE '%read every summary sentence%'"):
        if key not in live or live[key][0] != local_id:
            continue
        try:
            claims = json.loads(claims_json or '[]')
        except ValueError:
            continue
        skipped = sum(1 for claim in claims if isinstance(claim, dict) and live_site.SKIPPED in (claim.get('verdict'), (claim.get('verdict') or {}).get('verdict') if isinstance(claim.get('verdict'), dict) else None))
        _, name, _, prompt, answer = live[key]
        if skipped and not live_site.server_red_flags(answer, prompt):
            out.append((key, name, skipped))
    return sorted(out)


STATUS_OF_MATTER = {'settled': 'settled', 'ruled_against_or_penalised': 'ruled_against_or_penalised', 'criminal_conviction': 'criminal_conviction'}
# What makes a listed matter one that could be `serious`, by the matter list's own words for it (2026-10-08: the hint fired on
# 349 matters of 110 of 228 visible answers, one person's pending suit and a dismissed case among them; these keep 59 on 36,
# Roku's, Natera's, Grupo Mateus', Elderwood's and Northeast Georgia's among them: experiments/2026-10-08_would_hide_hint).
MATTER_GOVERNMENT = re.compile(r"\battorneys?[- ]general\b|\bprosecut\w*|\bMinist[ée]rio P[úu]blico\b|\bDepartment of Justice\b|\bDOJ\b|\bFTC\b|"
                               r"\bCFPB\b|\bSEC\b|\bEEOC\b|\bqui tam\b|\bFalse Claims\b|\bconsent (?:decree|order|judgment)\b|\bgovernment\b|"
                               r"\bregulators?\b|\bstate of \w+", re.I)
MATTER_GRAVE = re.compile(r"\bwrongful[- ]death\b|\bdeaths?\b|\bdied\b|\bkilled\b|\bfatal\w*|\babuse\w*|\bassault\w*|\bsexual\w*|"
                          r"\bchild(?:ren)?\b|\bminors\b|\bpatients?\b", re.I)
MATTER_CRIMINAL = re.compile(r"\bcriminal\b|\bguilty\b|\bplea\b|\bconvict\w*|\bindict\w*|\bdeferred prosecution\b", re.I)
MATTER_CLASS = re.compile(r"\bclass[- ]actions?\b|\bcollective actions?\b|\bPAGA\b|\bmass tort\b|\bmultidistrict\b", re.I)
MATTER_WRONGDOING = re.compile(r"\bfraud\w*|\bbrib\w*|\bkickbacks?\b|\bprice[- ]fixing\b|\bcartel\b|\bopioids?\b|\bsystemic\b|\bnationwide\b|"
                               r"\bmulti-?state\b", re.I)
# A survivor's or an estate's suit in the matter's first item: a death the list's words may not name (Northeast Georgia's
# "medical malpractice and negligence claims" was a surviving spouse's appeal, Clark v. Northeast Georgia Medical Center).
MATTER_DEATH_TEXT = re.compile(r"\bwrongful[- ]death\b|\bsurviving (?:spouse|wife|husband|widow|widower|children|son|daughter|parents?)\b|"
                               r"\bdecedent'?s?\b|\badministrat(?:or|rix) of (?:the )?estate\b|"
                               r"\bas (?:the )?(?:personal representative|executor|executrix) of\b", re.I)
MATTER_BUSINESS_OR_TECHNICAL = re.compile(r"\bpatents?\b|\btrademarks?\b|\bcopyright\w*|\btrade secrets?\b|\bbreach of (?:contract|warranty)\b|"
                                          r"\bcontract\w*\b|\binsurance coverage\b|\bduty[- ]to[- ]defend\b|\bindemnit\w*|\bconstruction defects?\b|"
                                          r"\bunfair competition\b|\bLanham\b|\bcompetitors?\b|\bbankruptcy\b|\btax\w*\b|\blicen[cs]es?\b", re.I)


def could_be_serious(matter, prompt):
    """Whether a listed matter could be a `serious` legal matter that isn't a business or technical one: never a dismissed
    one or one of unknown standing; a pending one a government brings, alleging deaths (in its words, or its first item
    names a survivor's or an estate's suit), abuse or harm to children, criminal, or a class action; a settled or ruled one
    also a fraud, bribery, cartel or opioid matter, or, when its words don't make it a business or technical matter, one
    whose first item shows a class action or whose words or item show $1M+."""
    what, status = matter.get('what') or '', matter.get('status')
    if status not in ('alleged_or_pending', *STATUS_OF_MATTER):
        return False
    items = [n for n in matter.get('items') or [] if isinstance(n, int)]
    text = live_site.cited_legal_text({'legal_severity_source': items[0]}, prompt) if items else ''
    marked = matter.get('kind') in ('criminal_case', 'class_action') or bool(MATTER_DEATH_TEXT.search(text)) or any(
        pattern.search(what) for pattern in (MATTER_GOVERNMENT, MATTER_GRAVE, MATTER_CRIMINAL, MATTER_CLASS))
    if status == 'alleged_or_pending':
        return marked
    if marked or MATTER_WRONGDOING.search(what):
        return True
    if MATTER_BUSINESS_OR_TECHNICAL.search(what):
        return False
    return bool(MATTER_CLASS.search(text) or live_site.MILLION_OR_MORE.search(what) or live_site.MILLION_OR_MORE.search(text))


def would_hide_if_named(answer_text, prompt, matter):
    """Whether the live site would hide the employer if its legal answer named this listed matter (its first item) as a
    `serious` matter of harm to people, with the matter's status, when it could be one (could_be_serious): a reviewer's hint
    that the kinds must be weighed."""
    items = [n for n in matter.get('items') or [] if isinstance(n, int)]
    if not items or not could_be_serious(matter, prompt):
        return False
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return False
    audit = answer.setdefault('rubric', {}).setdefault('audit', {})
    audit.update({'legal_severity': 'serious', 'legal_severity_source': items[0], 'allegation_gravity': 'harm_to_people',
                  'legal_status': STATUS_OF_MATTER.get(matter.get('status'), 'alleged_or_pending')})
    return bool(live_site.hide_reasons(json.dumps(answer), prompt))


# What makes an uncited matter one the gate holds an answer for (9.2.9, 2026-10-08): it alleges a death or abuse, in the
# matter list's words or as a survivor's or an estate's suit in its first item. Elderwood's and Northeast Georgia Health
# System's death suits had been published uncited, both models' legal answers naming a lesser matter.
MATTER_GRAVE_WORDS = re.compile(r"\bwrongful[- ]death\b|\bdeaths?\b|\bdied\b|\bkilled\b|\bfatal\w*|\bhomicide\b|\bmanslaughter\b|"
                                r"\babuse\w*|\bassault\w*|\bchild labou?r\b|\bforced labou?r\b|\btraffick\w*", re.I)


def uncited_death_items(answer_text, prompt):
    """The evidence items no legal answer cites that name a survivor's, an estate's or a wrongful-death suit
    (MATTER_DEATH_TEXT), first three: the gate checks such an answer even when it finds nothing against the employer."""
    try:
        rubric = json.loads(answer_text).get('rubric') or {}
    except (TypeError, ValueError):
        return []
    cited = {part.get(f'{q}_source') for part in (rubric.get('audit') or {}, rubric.get('impact') or {}) for q in completeness.LEGAL_QUESTIONS}
    return [n for n, item in sorted(claim_check.evidence_items(prompt or '').items())
            if n not in cited and MATTER_DEATH_TEXT.search(item.get('text') or '')][:3]


def uncited_grave_matters(answer_text, prompt, matters):
    """The listed matters none of whose items the legal answers cite that allege a death or abuse (MATTER_GRAVE_WORDS, or
    a survivor's or an estate's suit in the first item) and would hide the employer if its legal answer named them."""
    out = []
    for matter in completeness.uncited_matters(matters, answer_text):
        if matter.get('status') not in ('alleged_or_pending', *STATUS_OF_MATTER):
            continue
        items = [n for n in matter.get('items') or [] if isinstance(n, int)]
        text = live_site.cited_legal_text({'legal_severity_source': items[0]}, prompt) if items else ''
        if (MATTER_GRAVE_WORDS.search(matter.get('what') or '') or MATTER_DEATH_TEXT.search(text)) and would_hide_if_named(answer_text, prompt, matter):
            out.append(matter)
    return out


def review(keys=(), out=None):
    """Writes the review report for held answers (all, or `keys`): each answer's summaries and scorecard answers next to
    the evidence they cite, the claims the check couldn't confirm, and where the second opinion differs."""
    run = Run(large=False)
    rows = held_rows(run.db, set(keys))
    if not rows:
        print('No answers are held for review.')
        return None
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(out or REVIEW_DIR / f'review-{datetime.datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}-{secrets.token_hex(2)}.md')
    import scorecard_v11
    scorer = None if scorecard_v11.ADOPTED else review_scorer()
    if scorecard_v11.ADOPTED:
        # Every held answer and second opinion scored by the server in one run (scores_of reads them).
        items = {}
        for _, _, key, name, _, _, opinion, _, _, answer, prompt in rows:
            for text in (answer, opinion):
                if text:
                    items[hashlib.sha256(f'{text}\0{prompt}'.encode()).hexdigest()] = (text, prompt, name)
        try:
            SERVER_SCORES.update(server_scores(items))
        except Exception as error:  # noqa: BLE001
            print(f'(scores left out of the report: {str(error)[:120]})')
    lines = [f'# Large employers held for review ({len(rows)})', '',
             'Read each answer against its sources, then `release`, `reask --note` or `discard` it (python/ai_batch.py). A claim the check',
             "didn't confirm isn't asked again automatically: `reask --note` where it matters, or release as it is when the check is wrong.", '']
    for local_id, task, key, name, held_at, size_json, opinion, differ_json, claims_json, answer, prompt in rows:
        matters = run.db.execute('SELECT matters_json FROM ai_batch_review WHERE local_id = ? AND task = ? AND key = ?', (local_id, task, key)).fetchone()
        # 2.21.0 (the owner's cost goal): what the add checks flagged, first, so the read starts where an error is likeliest
        import evidence_gateway as eg
        markings = eg.marking_lines(local_id, key)
        flagged = list(markings)
        if str(local_id).startswith('hand-'):
            row_ = tracked_hand_row(key, local_id) or {}
            flagged += [w for w in row_.get('warnings') or [] if w not in markings and not str(w).startswith('notme marking: ')]
        if str(local_id).startswith('hand-'):
            approved = approvals_of(run.db, local_id, key, answer)
            if approved:
                lines += [f'## {name} ({key}): approved {len(approved)} of {required_approvals(local_id, run.db)} (by {", ".join(approved)}). You are an independent '
                          f'reader: read it in full yourself; your release publishes it only if you are not {", ".join(approved)}.', '']
        if flagged:
            lines += [f'## {name} ({key}): CHECK FIRST ({len(flagged)} flags from the add checks; read each against its item before the rest)', '']
            lines += [f'- {w}' for w in flagged] + ['']
        lines += review_section(key, name, local_id, json.loads(size_json or '{}') or {}, answer, opinion, json.loads(differ_json or '[]'),
                                json.loads(claims_json or '[]'), prompt, scorer, json.loads(matters[0]) if matters and matters[0] else None)
        # 9.127.3: the notme / other_party markings of serious-matter items the hand writer declared (add's check), for the reviewer
        if markings:
            lines += ['**Namesake and other-party markings (confirm each is another party\'s matter):**'] + [f'- {m}' for m in markings] + ['']
        # 2026-10-27 (rv-batch11: 21 of 52 reviewers could not read the answer's considered:, complain:/praise: or support lines, and
        # left answers held or reasked them for it): a hand answer's head lines as its writer recorded them
        if str(local_id).startswith('hand-'):
            row = tracked_hand_row(key, local_id)
            if row:
                head = row['compact'].split('\n## ')[0]
                lines += ['**The answer\'s head lines as recorded (considered:, notme:, complain:/praise:, support: and the levels):**', '',
                          '```', head.strip(), '```', '']
    out.write_text('\n'.join(lines))
    print(f'{len(rows)} held answer(s): {out}')
    return out


def review_scorer():
    """The v5 scorer fitted as the export does (python/export_scorecard.py), or None when it can't be built here."""
    try:
        import build_golden_dataset
        import export_scorecard
        import rubric_eval
        import scorecard
        sc = scorecard.version(export_scorecard.SCORECARD_VERSION)
        candidates, _ = build_golden_dataset.load_candidates()
        by_key = {c['employer_key']: c for c in candidates}
        answers = rubric_eval.load_answers(HERE / 'search_first_results' / 'train-v4s2-lite35.jsonl', sc)
        keys = [k for k in answers if k in by_key]
        targets = {m: [by_key[k]['legacy']['scores'][m] for k in keys] for m in rubric_eval.METRICS}
        return rubric_eval.Scorer([answers[k] for k in keys], targets, rb=sc, rules=False, fit_options=export_scorecard.FIT_OPTIONS, log=lambda *_: None)
    except Exception as error:  # noqa: BLE001 - the report goes without scores
        print(f'(scores left out of the report: {str(error)[:120]})')
        return None


def gated_answers(answer_text, prompt, name=''):
    """An answer's rubric after the citation gate as the server applies it (scorecard v6: the evidence's rules, and whether
    the employer is a staffing agency or job board)."""
    import evidence_meta
    evidence = evidence_meta.prompt_evidence(prompt)
    return claim_check.SC.gate(json.loads(answer_text).get('rubric') or {}, max(evidence, default=0), evidence=evidence,
                               context={'agency': pay_level.is_middleman(name)} if name else None)[0]


# Under scorecard v11 the review report's scores come from the server's own gate and scorer (scoreAnswersCli.ts): Python's
# fitted scorer is v10's and can't read medals. review() fills this for every held answer at once; a miss asks for one.
SERVER_SCORES = {}


def server_scores(items):
    """{id: scores} for {id: (answer_text, prompt, name)}, scored by the server as it publishes them (one tsx run)."""
    import subprocess
    import tempfile
    payload = {}
    for id_, (answer_text, prompt, name) in items.items():
        try:
            payload[id_] = {'answer': json.loads(answer_text).get('rubric') or {}, 'prompt': prompt or '',
                            'agency': bool(name) and pay_level.is_middleman(name)}
        except (TypeError, ValueError):
            continue
    if not payload:
        return {}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'answers.json'
        path.write_text(json.dumps(payload))
        subprocess.run(['npx', 'tsx', 'src/searching/scorecard/scoreAnswersCli.ts', str(path)], cwd=HERE.parent / 'server',
                       check=True, capture_output=True, text=True, timeout=600)
        return json.loads((Path(folder) / 'answers.scores.json').read_text())


def default_levels(answer):
    """2026-10-27 (rv-batch15: National Brain Tumor Society, ScaleJet and Robert Walters reasked, and Minnesota Women's Care and Casey Trees
    before, over "job_freedom=some and career_growth=some cite no item"): an unanswered question is stored at its reference level with no
    source, as `add` builds it. Those are named here as defaults, so a reviewer does not take them for claims (a reask costs a re-record)."""
    rubric = answer.get('rubric') or {}
    reference = getattr(claim_check.SC, 'REFERENCE', {}) or {}
    # only the review levels whose reference is a middle level (some, mixed, busy): a `none_found` answer is a finding of absence a
    # reviewer checks against the evidence (Baylor's layoffs, rv-batch15), never a default to pass over
    part = rubric.get('qualityOfLife') or {}
    found = [f'qualityOfLife.{key}={level}' for key, level in part.items() if key in reference and level == reference[key]
             and level not in ('none_found', 'none', 'unknown') and part.get(key + claim_check.SC.SOURCE_SUFFIX) in (None, '', 0)]
    if not found:
        return []
    return ['Defaults, not claims: ' + ', '.join(sorted(found)) + ' (the middle level an unanswered review question is stored at, with no '
            'source; it needs no item: change it only if an item states a different level, never reask for its missing citation)', '']


def banded_basis(answer):
    """2026-10-27 (rv-batch13 Riggs, rv-batch14 ImpactLife: reviewers held an answer over "poor treatment of staff reported" with
    treatment unknown): the review levels code sets from the review page's own sub-ratings (scorecard.banded, v7), each with the
    ratings it rests on, so a penalty set that way is read against its basis."""
    scorecard = claim_check.SC   # the scorecard version in force
    qol = ((answer.get('rubric') or {}).get('qualityOfLife') or {})
    try:
        done = scorecard.banded(dict(qol))
    except Exception:  # noqa: BLE001 - the print goes without it
        return []
    out = []
    for key, ratings, *_ in scorecard.REVIEW_BANDS:
        if done.get(key) != qol.get(key):
            shown = ', '.join(f"{r.removeprefix('rating_').replace('_', ' ')} {qol[r]}" for r in ratings if isinstance(qol.get(r), (int, float)))
            out.append(f"  {key} is {done.get(key)} by code from the review page's sub-ratings ({shown}, item "
                       f"{done.get(key + scorecard.SOURCE_SUFFIX)}), not the answer's {qol.get(key) or 'unset'}: a penalty on it rests on those ratings")
    return out


def scores_of(scorer, answer_text, prompt, name=''):
    import scorecard_v11
    if scorecard_v11.ADOPTED:
        key = hashlib.sha256(f'{answer_text}\0{prompt}'.encode()).hexdigest()
        if key not in SERVER_SCORES:
            try:
                SERVER_SCORES.update(server_scores({key: (answer_text, prompt, name)}))
            except Exception:  # noqa: BLE001 - the report goes without scores
                return None
        found = SERVER_SCORES.get(key)
        return {**{metric: round(float(found[metric])) for metric in ('audit', 'impact', 'qualityOfLife')}, 'penalties': found.get('penalties') or []} if found else None
    if not scorer:
        return None
    try:
        gated = gated_answers(answer_text, prompt, name)
        scores = scorer.scores_p1(gated)
        return {**{metric: round(float(scores[metric])) for metric in ('audit', 'impact', 'qualityOfLife') if metric in scores},
                'penalties': scores.get('penalties') or []}
    except Exception:  # noqa: BLE001
        return None


def middle_of(vectors):
    """The index of the score vector nearest (summed absolute difference) the given vectors' mean; None never wins, the
    earliest on a tie, and the first given when fewer than three are scored."""
    valid = [(index, vector) for index, vector in enumerate(vectors) if vector]
    if len(valid) < 3:
        return valid[0][0] if valid else 0
    mean = [sum(vector[d] for _, vector in valid) / len(valid) for d in range(len(valid[0][1]))]
    return min(valid, key=lambda item: (sum(abs(x - m) for x, m in zip(item[1], mean)), item[0]))[0]


def middle_answer(key, texts, prompt, name, scorer):
    """Of one employer's answers (send --asks), the index of the one whose scores lie nearest their average, each scored
    as it would be published: the claim rules needing no model, our own data, the completeness rules and the server's
    gate (as experiments/2026-10-04_three_asks_consensus measured it)."""
    measured = own_data.measure({key: (name, prompt)}).get(key)
    with_items, _ = own_data.add_evidence(prompt, measured)
    company = claim_check.own_site(with_items)[0] or name
    vectors = []
    for text in texts:
        try:
            bad = claim_check.rule_failures(text, with_items)
            finished = claim_check.drop_claims(text, bad) if bad else text
            finished, _ = own_data.apply(finished, with_items)
            finished, _ = completeness.apply(finished, with_items, company)
            scores = scores_of(scorer, finished, with_items, name)
            vectors.append([scores['audit'], scores['qualityOfLife'], scores['impact']] if scores else None)
        except Exception:  # noqa: BLE001 - an answer that can't be scored isn't kept over one that can
            vectors.append(None)
    return middle_of(vectors)


def pay_rule_entry(local_id, key):
    """What the pay rule did to this answer (claim_checks/pay_rule.jsonl), or None."""
    log = claim_check.OUT / 'pay_rule.jsonl'
    entries = [json.loads(line) for line in (log.read_text().splitlines() if log.exists() else []) if f'"{local_id}"' in line]
    return next((entry for entry in reversed(entries) if entry['key'] == key), None)


def log_entries(log, local_id, key):
    """The entries of a claim_checks log for one answer."""
    path = claim_check.OUT / log
    return [entry for entry in (json.loads(line) for line in (path.read_text().splitlines() if path.exists() else []) if f'"{local_id}"' in line)
            if entry.get('key') == key and entry.get('local_id') == local_id]


def earlier_rewrites(key, local_id):
    """2026-11-01 (111 employers were written three or more times in a day; the League for People with Disabilities and Fiserv were sent back
    for the same set-aside item each time): the notes of this employer's earlier answers that a reviewer sent back, oldest first."""
    try:
        db = sqlite3.connect(f'file:{CACHE_DB}?mode=ro', uri=True, timeout=30)
    except sqlite3.Error:
        return []
    try:
        return [n for (n,) in db.execute("SELECT note FROM ai_batch_review WHERE key = ? AND status = 'reasked' AND local_id != ? AND local_id LIKE 'hand-%' "
                                         "AND note IS NOT NULL AND note NOT LIKE 'Re-record: this held answer predates%' ORDER BY reviewed_at_ms", (key, local_id))]
    except sqlite3.Error:
        return []
    finally:
        db.close()


def review_section(key, name, local_id, size, answer_text, opinion, differ, claims, prompt, scorer, matters=None):
    evidence = claim_check.evidence_items(prompt)
    cite = lambda n: (f"[{n}] {evidence[n]['domain']}{', ' + evidence[n]['date'] if evidence[n]['date'] else ''}: {evidence[n]['text'][:260]}"
                      + (f" <{evidence[n]['url']}>" if evidence[n]['url'] else '')) if n in evidence else f'[{n}] (not in the evidence)'
    answer = json.loads(answer_text)
    names = {'audit': 'Org Health', 'impact': 'Impact', 'qualityOfLife': 'Quality of life'}
    first, second = scores_of(scorer, answer_text, prompt, name), scores_of(scorer, opinion, prompt, name) if opinion else None
    size_words = {'open_roles': lambda v: f'{v:,} open roles', 'employees': lambda v: f'{v:,} employees stated',
                  'deep_results': lambda v: f'{v} deep results', 'reasked': lambda v: 'asked again in review'}
    size_text = ', '.join(size_words[k](v) for k, v in size.items() if k in size_words)
    if size.get('gate') == 'negative':
        size_text = 'held by the negative-findings gate'
    if size.get('hold') == 'hand_switch':
        size_text = 'held for review: every worker hand answer waits until a spot check passes (HOLD_ALL_HAND_ANSWERS)'
    lines = [f'## {name} (`{key}`)', '', f'{size_text or "large"} · answer {local_id}' + (' · second attempt' if claim_check.RETRY_MARKER in prompt else ''), '']
    earlier = earlier_rewrites(key, local_id) if str(local_id).startswith('hand-') else []
    if earlier:   # 2026-11-01 (manual 2.31.19): a repeat; the finding a writer already received and did not fix is the reviewer's to fix
        lines += [f'**REPEAT**: this employer was already sent back {len(earlier)} time(s) for a full re-record. A finding below that the writer was '
                  'already given is yours to fix now with the fix options (do not send it round again). Earlier findings: ' +
                  ' || '.join(' '.join(n.split())[:260] for n in earlier[-3:]), '']
    if size.get('gate') == 'negative':
        lines += ['Findings against it: ' + '; '.join(size.get('negative') or []),
                  'Why a person settles it: ' + '; '.join(size.get('held_because') or ['the checks are still running'])]
        if size.get('proposed'):
            lines.append('What the gate would change: ' + '; '.join(size['proposed']))
        lines.append('')
    if first:
        lines.append('Scores: ' + ' · '.join(f'{names[m]} {first.get(m)}' + (f' (second opinion {second.get(m)})' if second and second.get(m) != first.get(m) else '')
                                         for m in ('audit', 'impact', 'qualityOfLife')))
        if first.get('penalties'):
            lines.append('Penalties: ' + '; '.join(first['penalties']))
            lines += banded_basis(answer)
        lines.append('')
    lines += default_levels(answer)
    # 2.1.0 (the coordinator, after batch 6): the impact chips line, printed as stored (a stored `none none none` is a real line)
    stored_chips = ((answer.get('rubric') or {}).get('impact') or {}).get('chips')
    lines.append('Impact chips: ' + (' '.join(str(c) for c in stored_chips) if isinstance(stored_chips, list) and stored_chips
                                    else 'none recorded (the answer has no chips list)'))
    lines.append('')
    if not answer.get('identified', True):
        lines += ['**Not identified**: the model couldn\'t tell which employer this is.', '']
    legal = next((c for c in claims if claim_check.is_legal_claim(c) and 'gravity' in c), None)
    if legal:
        stored = ((answer.get('rubric') or {}).get('audit') or {}).get(claim_check.SC.GRAVITY['question'])
        lines += [f"Seriousness of the most serious legal matter: {legal.get('gravity')}"
                  + (' (counts in this score)' if stored else ' (not stored: the check didn\'t uphold the matter)')
                  + ('; **the employer isn\'t the one accused** (the claim fails)' if legal.get('accused') is False else '') + '.', '']
    pay = pay_rule_entry(local_id, key)
    if pay:
        said = f" (the model said {pay.get('model')})" if pay.get('model') else ''
        lines += [{'set': f"Pay: set from its own job ads{said}.",
                   'agreed': 'Pay: the model agreed with its pay data or our estimate.',
                   'unknown after the double check': f"Pay: made unknown: its source doesn't compare pay with the market{said}"
                                                     + (f" ({pay.get('reason')[:200]})" if pay.get('reason') else '') + '.',
                   'kept after the double check': f"Pay: kept after the double check{said}" + (f" ({pay.get('reason')[:200]})" if pay.get('reason') else '') + '.'}
                  .get(pay['outcome'], f"Pay: {pay['outcome']}."), '']
    # 2026-10-29 (rv-pass17..20: Bayada and iHeartMedia held four times over a logged `operating_history 5_to_20_years` that a later
    # fix had raised to over_20_years): each logged change is set beside the answer's stored level, and one it no longer holds is marked
    rubric = answer.get('rubric') or {}

    def stored_level(question):
        for part in ('audit', 'qualityOfLife', 'impact'):
            if question in (rubric.get(part) or {}):
                return (rubric.get(part) or {}).get(question)
        return None

    def now_note(question, level):
        stored = stored_level(question)
        return '' if stored is None or str(stored) == str(level) else f' (since changed: stored now **{stored}**)'
    owned = log_entries('own_data.jsonl', local_id, key)
    if owned:
        sets = []
        for entry in owned:
            question, _, level = str(entry['set']).partition(' ')
            sets.append(entry['set'] + now_note(question, level.split(' ')[0]))
        lines += ['Set from our own data and filings at add: ' + '; '.join(sets) + '.', '']
    raised = log_entries('completeness.jsonl', local_id, key)
    if raised:
        lines.append('Raised by the completeness rules at add (a record in the evidence the answer left out):')
        lines += [f"- {entry['question']}: {entry.get('from') or 'none'} → **{entry['to']}** ({entry['kind']}) — {cite(entry['n'])}"
                  + now_note(entry['question'], entry['to']) for entry in raised]
        lines.append('')
    # The claims to settle: those that fail by the check's own rules (a routine answer only when the evidence contradicts it),
    # then the partly supported ones; routine answers no text states are only counted.
    fails = lambda c: c.get('verdict') == 'unchecked' or claim_check.failed({**c, 'verdict': {'verdict': c.get('verdict')}})
    failing = [c for c in claims if fails(c)]
    # Answers checked before the pay-attribution rule fail it here too (release --drop-failed drops them).
    failing += [{**c, 'verdict': c['verdict']['verdict'], 'reason': c['verdict']['reason']}
                for c in claim_check.rule_failures(answer_text, prompt) if all(c['claim'] != f['claim'] for f in failing)]
    partly = [c for c in claims if not fails(c) and c.get('verdict') == 'partly_supported' and c.get('mode') not in ('ordinary', 'assertive')]
    routine = sum(1 for c in claims if not fails(c) and c.get('mode') in ('ordinary', 'assertive') and c.get('verdict') != 'supported')
    lines.append(f'### Claims that fail the check ({len(failing)} of {len(claims)} checked)')
    for claim in failing:
        lines.append(f"- **{claim.get('verdict') or 'no citation'}** · {claim['score']} {claim['kind']} {claim['key']}: {claim['claim'][:300]}")
        if claim.get('reason'):
            lines.append(f"  - check: {claim['reason'][:300]}")
        for n in claim.get('cited') or []:
            lines.append(f'  - {cite(n)}')
    if not failing:
        lines.append('- none')
    # A windowed answer citing a source with no date: the citation gate can't tell whether its matter is in the window.
    undated = claim_check.undated_windowed(answer_text, prompt)
    if undated:
        lines += ['', '### Windowed answers citing an undated source: check the matter\'s date']
        lines += [f'- {question} ({years}-year window): {cite(n)}' for question, n, years in undated]
    if partly:
        lines += ['', f'### Partly supported ({len(partly)}): the evidence says something weaker, or only part of it']
        for claim in partly:
            lines.append(f"- {claim['score']} {claim['kind']} {claim['key']}: {claim['claim'][:240]}" + (f" — check: {claim['reason'][:200]}" if claim.get('reason') else ''))
    lines += ['', f"{routine} routine answer(s) that no evidence states (they fail only when it contradicts them); "
                  f"{sum(1 for c in claims if c.get('verdict') == 'supported')} supported."]
    lines += ['', f'### Where the second opinion ({SECOND_OPINION_MODEL}) differs ({len(differ)} answers)' if opinion else '### No second opinion (it failed)']
    for score in ('audit', 'qualityOfLife', 'impact', ''):
        rows = [row for row in differ if row['score'] == score]
        if not rows:
            continue
        gap = (second[score] - first[score]) if score and first and second and first.get(score) is not None and second.get(score) is not None else None
        heading = names.get(score, 'Unreadable') + (f': {first[score]} vs {second[score]} ({gap:+d})' if gap is not None else '')
        if gap is not None and abs(gap) < 5:
            lines.append(f'- {heading}, little effect: ' + ', '.join(f"{row['question']} {row['primary']} → {row['second']}" for row in rows))
            continue
        lines.append(f'- **{heading}**')
        for row in rows:
            lines.append(f"  - {row['question']}: **{row['primary']}** [{row.get('primary_source')}] vs second opinion **{row['second']}** [{row.get('second_source')}]")
            for n in {row.get('primary_source'), row.get('second_source')} - {None}:
                if isinstance(n, int):
                    lines.append(f'    - {cite(n)}')
    if matters is not None:
        missed = completeness.uncited_matters(matters, answer_text)
        lines += ['', f'### Matters in the evidence ({len(matters)}, listed by {MATTER_LIST_MODEL}): {len(missed)} that the legal answers cite no item of']
        for matter in matters:
            mark = ' — **not cited by the legal answers**' if matter in missed else ' (not accused)' if matter.get('accused') is False else ''
            # A hint, not a verdict (2026-10-08: Grupo Mateus', Natera's and Roku's legal answers named a spared matter beside
            # one that hides): would the employer hide if the legal answer named this matter, graded `serious`?
            if matter in missed and would_hide_if_named(answer_text, prompt, matter):
                mark += ' — **would hide it if the legal answer named it as serious harm: settle which matter is the most serious**'
            lines.append(f"- {matter.get('kind')}, {matter.get('year') or 'year unknown'}, {matter.get('status')}: {matter.get('what', '')[:200]} "
                         f"{matter.get('items')}{mark}")
    lines += ['', '### Summaries']
    for part, field, label in (('audit', 'summary', 'Org Health'), ('impact', 'impactSummary', 'Impact'), ('qualityOfLife', 'employeeQualityOfLifeSummary', 'Quality of life')):
        text = (answer.get(part) or {}).get(field) or ''
        lines.append(f'**{label}:** {text}')
        for n in sorted({int(n) for group in claim_check.CITATION.findall(text) for n in group.split(',')}):
            lines.append(f'  - {cite(n)}')
        lines.append('')
    lines.append('### Every answer and its source')
    rubric = answer.get('rubric') or {}
    for score in ('audit', 'qualityOfLife', 'impact'):
        part = rubric.get(score) or {}
        for question, value in part.items():
            if question.endswith('_source') or isinstance(value, list):
                continue
            source = part.get(f'{question}_source')
            lines.append(f'- {score}.{question}: **{value}**' + (f' — {cite(source)}' if isinstance(source, int) else ''))
        for question, value in part.items():
            if isinstance(value, list) and value:
                lines.append(f"- {score}.{question}: " + '; '.join(f"{item.get('item')}" + (f" [{item.get('source')}]" if item.get('source') else '') for item in value if isinstance(item, dict)))
    lines += ['', '---', '']
    return lines


def chosen_drops(run, row, drop=(), drop_failed=False, keep=(), unset=()):
    """(answer, the summary sentences to drop) for a held row: those containing the `drop` texts (each matching exactly one
    sentence) and, with drop_failed, those the check failed by its own rules that are whole sentences of the summary."""
    local_id, task, key = row[:3]
    answer, claims_json = run.db.execute('SELECT i.answer, r.claims_json FROM ai_batch_items i JOIN ai_batch_review r ON r.local_id = i.local_id '
                                         'AND r.task = i.task AND r.key = i.key WHERE i.local_id = ? AND i.task = ? AND i.key = ?',
                                         (local_id, task, key)).fetchone()
    data = json.loads(answer)
    summaries = [(score, sentence.strip()) for score, (part, field) in claim_check.ANSWER_SUMMARIES.items()
                 for sentence in claim_check.sentences((data.get(part) or {}).get(field, ''))]
    removed = []
    for name in unset:   # an answer the reviewer found unsupported, back to its question's fallback (as a failed claim is),
        score, _, question = name.partition('.')   # or one item of a list answer (score.question:item)
        question, _, item = question.partition(':')
        given = (data.get('rubric') or {}).get(score, {}).get(question, ...) if score in claim_check.ANSWER_SUMMARIES else ...
        if given is ... or (item and not any(isinstance(e, dict) and e.get('item') == item for e in given or [])):
            raise SystemExit(f'"{name}" is not an answer of this employer: give it as score.question, or score.question:item for one '
                             'item of a list (e.g. audit.data_breaches, qualityOfLife.complaint_themes:retaliation).')
        shown = item or given
        removed.append({'kind': 'answer', 'score': score, 'key': f'{question}:{item}' if item else question,
                        'claim': f'{question}: {shown} (unset in review)'})
    for text in drop:
        found = [(score, sentence) for score, sentence in summaries if text in sentence]
        if len(found) != 1:
            raise SystemExit(f'"{text}" matches {len(found)} summary sentences: give a text that matches exactly one.')
        removed.append({'kind': 'summary', 'score': found[0][0], 'claim': found[0][1]})
    if drop_failed:
        whole = {sentence for _, sentence in summaries}
        for claim in json.loads(claims_json or '[]'):
            if not claim_check.failed({**claim, 'verdict': {'verdict': claim.get('verdict')}}):
                continue
            if any(text in claim['claim'] for text in keep):   # the reviewer found the check wrong here
                continue
            if claim.get('kind') == 'answer':   # back to its question's fallback, as the automatic drop does
                removed.append({'kind': 'answer', 'score': claim['score'], 'key': claim['key'], 'claim': claim['claim']})
            # A piece of a sentence the old splitter cut at an abbreviation isn't dropped: it would leave the rest garbled.
            elif claim['claim'].strip() in whole and all(claim['claim'].strip() != r['claim'] for r in removed):
                removed.append({'kind': 'summary', 'score': claim['score'], 'claim': claim['claim'].strip()})
        # Answers checked before the rules that need no model (claim_check.rule_checks, the pay attribution) fail them here.
        prompt = run.db.execute('SELECT prompt FROM ai_batch_items WHERE local_id = ? AND task = ? AND key = ?', (local_id, task, key)).fetchone()[0]
        for claim in claim_check.rule_failures(answer, prompt):
            if any(text in claim['claim'] for text in keep) or any(claim['claim'] == r['claim'] for r in removed):
                continue
            if claim['kind'] == 'answer':
                removed.append({'kind': 'answer', 'score': claim['score'], 'key': claim['key'], 'claim': claim['claim']})
            elif claim['claim'] in whole:
                removed.append({'kind': 'summary', 'score': claim['score'], 'claim': claim['claim']})
    return answer, removed


RELEASE_NOTE_MIN = 40   # CLAUDE.md: the release note says what the reviewer checked


# A fix that refused or failed leaves a marker for its key, and release refuses while it's there (2026-10-17: twice in one
# night a reviewer chained a refused `fix` with `release`, so the unfixed answer went out: Community Health Network, AceStack).
FIX_FAILED_DIR = REVIEW_DIR / 'fix-failed'


def _fix_marker(key):
    return FIX_FAILED_DIR / (hashlib.sha1(key.encode()).hexdigest()[:16] + '.txt')


def review_receipts(kind, key, local_id, answer_text, note, session, lines=()):
    """(problems, cited, codes, who) for a release or fix (2026-10-26, evidence_gateway.py). The items it must have opened: all
    items the answer cites (its hand compact, else the stored answer), or with `lines` (a changed-lines review) only those the
    named lines and summary blocks cite. The note's `receipts:` line must give a code for each, verified against the session."""
    import evidence_gateway as eg
    row = tracked_hand_row(key, local_id) if local_id.startswith('hand-') else None
    if row and row.get('compact'):
        cited = eg.cited_in_lines(row['compact'], lines) if lines else eg.cited_numbers(row['compact'])
    else:
        cited = eg.cited_numbers(answer_text or '')
    problems, codes = eg.check_review(kind, key, session, note, cited)
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
    finally:
        db.close()
    return problems, cited, codes, who


def _gate(session, action, rows):
    """The role check of evidence_gateway (2026-10-26) for a command that acts on held answers: ROWS are (local_id, key) pairs (no
    local_id for a key-level act such as reopen). session None is an in-process caller (a script or a test): not checked here."""
    keys = {key for _, key in rows}
    if len(keys) > 10:
        # 2026-10-27 (item 6): a bulk act over more than 10 keys takes a snapshot first; a snapshot that fails refuses the act
        import backup_data as bd
        bd.require_snapshot(f'ai_batch {action} over {len(keys)} keys', count=len(keys))
    if session is None:
        return
    import evidence_gateway as eg
    if not rows:
        eg.authorise(session or None, action)
    for local_id, key in rows:
        eg.authorise(session or None, action, key=key, local_id=local_id)


def release(keys, note='', drop=(), drop_failed=False, keep=(), unset=(), dry_run=False, ignore_failed_fix=False, all_rows=False,
            session=None, lines=()):
    """Publishes held answers: the server applies them within a minute. For one employer, after reading it, sentences can go
    first (chosen_drops), refused when that cuts a summary too far (`fix` it, or reask it, instead). With dry_run, says
    what would be dropped and changes nothing. A key with two or more held rows is released only by `--local-id` (the one
    read) or, explicitly, `all_rows` (9.100.4)."""
    if not dry_run and len(note.strip()) < RELEASE_NOTE_MIN:
        raise SystemExit('Say in --note what you checked against the sources (CLAUDE.md). Nothing released.')
    failed = [key for key in keys if _fix_marker(key).exists()]
    if failed and not ignore_failed_fix:
        raise SystemExit(f"The last `fix` of {', '.join(failed)} failed or was refused, so nothing of it was saved: fix it again "
                         '(or pass --ignore-failed-fix after reading the held answer as it stands). Nothing released.')
    run = Run(large=False)
    rows = held_rows(run.db, set(keys))
    if not rows:
        raise SystemExit('None of these keys has an answer held for review.')
    if not dry_run:
        _gate(session, 'release', [(row[0], row[2]) for row in rows])   # 2026-10-26: the role (evidence_gateway.authorise)
    # 9.100.4 (the review lead, 2026-10-22): `release KEY` without --local-id released every held row of the key, so an
    # older, unread row went out with the one read (Capital Health: hand-2026-10-20-hk-16 beside the new re-record).
    if _only_local_id() is None and not all_rows:
        by_key = {}
        for local_id, task, key, *_ in rows:
            by_key.setdefault(key, []).append(local_id)
        several = {key: ids for key, ids in by_key.items() if len(ids) > 1}
        if several:
            raise SystemExit('Two or more answers are held for ' + '; '.join(f"{key}: {', '.join(ids)}" for key, ids in several.items())
                             + '. Release the one you read with --local-id (discard the other with `discard --local-id`), or pass '
                             '--all-rows after reading every one. Nothing released.')
    # 2026-10-18: reviewers released 75 older model answers whose employers already had a newer, live hand answer, and the
    # server applied them over it (python/experiments/tools/restore_superseded.py undid it). A held answer older than an
    # applied one of the same key is superseded: discard it instead.
    superseded = [(local_id, key) for local_id, task, key, *_ in rows
                  if run.db.execute('''SELECT 1 FROM ai_batch_items n JOIN ai_batch_items h ON h.local_id = ? AND h.task = ? AND h.key = ?
                                       WHERE n.key = h.key AND n.task = h.task AND n.local_id != h.local_id AND n.answer IS NOT NULL
                                       AND n.applied_at_ms > 0 AND n.answered_at_ms > h.answered_at_ms''', (local_id, task, key)).fetchone()]
    if superseded:
        raise SystemExit('A newer answer of ' + ', '.join(f'{key} ({local_id})' for local_id, key in superseded)
                         + ' is already live: this one is superseded. `discard --local-id` it instead. Nothing released.')
    if (drop or drop_failed or unset) and len(rows) != 1:
        raise SystemExit('Drop sentences from one employer at a time.')
    if dry_run and not (drop or drop_failed or unset):
        print(f"Would drop 0 claim(s).\nRelease would go ahead for {len(rows)} answer(s), given a --note.")
        return
    # 2026-10-26 (evidence_gateway.py): the reviewer's note proves each item it says it opened, and every item the checked lines cite.
    reviewed = []
    # session None: an in-process caller (a script or a test); the guardrail "evidence receipts" backstops it. The command line always
    # passes its --session (empty when none was given), which is refused here.
    if not dry_run and session is not None:
        if not session:
            raise SystemExit('release needs --session S (python3 python/evidence_gateway.py session start --who NAME); the note carries the '
                             'receipts of the items opened (2026-10-26). Nothing released.')
        for row in rows:
            problems, cited, codes, who = review_receipts('release', row[2], row[0], row[9], note, session, lines)
            if problems:
                raise SystemExit(f'{row[2]}: not released: the receipts are missing or wrong (evidence_gateway.py):\n  ' + '\n  '.join(problems)
                                 + '\nNothing released.')
            reviewed.append((row[0], row[2], cited, codes, who))
    if drop or drop_failed or unset:
        local_id, task, key = rows[0][:3]
        answer, removed = chosen_drops(run, rows[0], drop, drop_failed, keep, unset)
        new = claim_check.drop_claims(answer, removed)
        cut = claim_check.cut_too_far(answer, new, removed)
        if dry_run:
            print(f"Would drop {len(removed)} claim(s):\n" + '\n'.join(f"  - {r['score']} {r['kind']}: {r['claim']}" for r in removed)
                  + (f"\nThat cuts the {', '.join(cut)} summary too far: release would refuse (`fix` it)." if cut else '\nRelease would go ahead.'))
            return
        if cut:
            raise SystemExit(f"That cuts the {', '.join(cut)} summary too far: `fix` it (written again, kept held) or reask it. Nothing released.")
        with run.db:
            run.db.execute('UPDATE ai_batch_items SET answer = ? WHERE local_id = ? AND task = ? AND key = ?', (new, local_id, task, key))
        note = (note + ' ' if note else '') + f"Dropped {len(removed)} claim(s): " + ' | '.join(r['claim'][:80] for r in removed)
        print(f"Dropped {len(removed)} claim(s) before release:\n" + '\n'.join(f"  - {r['score']} {r['kind']}: {r['claim']}" for r in removed))
    # 2026-10-28 (the owner: "accuracy over cost & speed, so if it means adding 2+ more review layers, then that's what we do"; the
    # audits found 18 of 186 released answers wrong after one review): a hand answer is published only when REQUIRED_APPROVALS
    # different reviewers have released the same text (its sha256). A release short of that records the approval and keeps it held
    # for the next reviewer; a `fix` that changes the answer's substance (substance_sha: levels, medals, figures, citations) starts the
    # approvals again, one that only rewords a summary keeps them (the owner, 2026-11-04).
    if reviewed:
        waiting = record_approvals(run, rows, reviewed, note)
        if waiting:
            for local_id, key, have, need in waiting:
                print(f'{key}: approval {have} of {need} recorded ({local_id}); it stays held for another independent reviewer')
            rows = [row for row in rows if row[0] not in {w[0] for w in waiting}]
            reviewed = [r for r in reviewed if r[0] not in {w[0] for w in waiting}]
            if not rows:
                return
    with run.db:
        for local_id, task, key, *_ in rows:
            run.db.execute('UPDATE ai_batch_items SET applied_at_ms = NULL WHERE local_id = ? AND task = ? AND key = ? AND applied_at_ms = ?',
                           (local_id, task, key, HELD))
            run.db.execute("UPDATE ai_batch_review SET status = 'released', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = ? AND key = ?",
                           (now_ms(), note, local_id, task, key))
    if reviewed:
        import evidence_gateway as eg
        for local_id, key, cited, codes, who in reviewed:
            eg.store_review('release', local_id, key, session, who, cited, codes)
        import audits   # 2026-10-27 (the owner's third fail line): every released hand answer is audited after release
        for local_id, key, cited, codes, who in reviewed:
            audits.route_released(local_id, key, cited)
        # 2026-10-28 (rv-batch21: nine fixes released, no hold cleared; 467 holds open): the reviewer who releases an employer's fix clears
        # each open checker hold on it that someone else placed, with the release note (checker_holds.clear's own checks: the releaser,
        # the hold's items read in this session); a refusal is printed and the hold stays for a hold_clear session
        import checker_holds as ch
        for local_id, key, cited, codes, who in reviewed:
            db = ch.connect()
            try:
                open_holds = db.execute('SELECT id, held_by FROM checker_holds WHERE key = ? AND cleared_at_ms IS NULL', (key,)).fetchall()
            finally:
                db.close()
            for hold_id, held_by in open_holds:
                if (held_by or '').casefold() == (who or '').casefold():
                    continue
                try:
                    ch.clear(key, hold_id, who, f'cleared at the release of the fix: {note}'[:2000], session)
                except SystemExit as error:
                    print(f'{key}: hold #{hold_id} not cleared at release ({str(error).splitlines()[0][:200]})')
    import run_log   # 2026-10-27 (safeguards J)
    for row in rows:
        run_log.record('release', session=session, key=row[2], local_id=row[0], outcome='released')
    print(f"Released {len(rows)} answer(s): {', '.join(row[3] for row in rows)}")


REQUIRED_APPROVALS = 2   # 2026-10-28 (the owner): two independent full reads before a hand answer is published
# 2026-10-28 (the owner: "can you try a third reviewer? Let's see if that's worth it"): the answers of a test cohort need more
# approvals; the file maps local_id -> the approvals it needs (agent/score_logs/required_approvals.json, written by the coordinator)
REQUIRED_FILE = HERE.parent / 'agent' / 'score_logs' / 'required_approvals.json'


def is_large_review(db, local_id: str) -> bool:
    """A held answer of a large employer (its review row's size: LARGE_OPEN_ROLES open roles or LARGE_EMPLOYEES employees)."""
    try:
        row = db.execute('SELECT size_json FROM ai_batch_review WHERE local_id = ?', (local_id,)).fetchone() if db is not None else None
    except sqlite3.OperationalError:
        row = None
    try:
        size = json.loads(row[0] or 'null') or {} if row else {}
    except ValueError:
        size = {}
    return isinstance(size, dict) and ('open_roles' in size or 'employees' in size)


def hides_on_site(db, local_id: str) -> bool:
    """The held answer would hide its employer on the live site (live_site.server_red_flags: a hiding rule, a grave matter, a death)."""
    try:
        row = db.execute('SELECT answer, prompt FROM ai_batch_items WHERE local_id = ?', (local_id,)).fetchone() if db is not None else None
    except sqlite3.OperationalError:
        row = None
    if not row or not row[0]:
        return False
    import live_site
    return bool(live_site.server_red_flags(row[0], row[1]))


def required_approvals(local_id: str, db=None) -> int:
    """The approvals LOCAL_ID needs: the test cohort's file entry, else REQUIRED_APPROVALS, doubled for a large employer (the owner,
    2026-10-28: "the cost of getting things wrong for large employers is higher so be 2x as careful for large employers"). An answer
    that hides its employer on the live site needs one (the owner, 2026-10-28: "when we realize an employer has a grave misconduct that
    would hide it on the site, then stop trying to get everything perfect. We won't be showing it anyway"; CLAUDE.md: only the reasons
    it hides are checked)."""
    if hides_on_site(db, local_id):
        return 1
    base = REQUIRED_APPROVALS * (2 if is_large_review(db, local_id) else 1)
    try:
        return max(base, int(json.loads(REQUIRED_FILE.read_text()).get(local_id, base)))
    except (OSError, ValueError, TypeError):
        return base


_SUMMARY_FIELDS = (('audit', 'summary'), ('impact', 'impactSummary'), ('qualityOfLife', 'employeeQualityOfLifeSummary'))
_FIGURES = re.compile(r'\[\d+\]|\d[\d,.]*')


def substance_sha(answer: str) -> str:
    """What a release approves (the owner, 2026-11-04: "keep approvals after a fix"): the answer with the wording of each summary taken
    out but every figure and citation marker in it kept ("[33]", "$7.75 million", "2021"). A fix that only rewords a sentence keeps
    the approvals already given; one that changes a level, a medal, a staff count, a source, or a figure or citation in a summary
    is a different answer and starts again. An answer that is not JSON hashes as its whole text."""
    try:
        data = json.loads(answer or '')
    except ValueError:
        return hashlib.sha256((answer or '').encode()).hexdigest()
    figures = {}
    for part, field in _SUMMARY_FIELDS:
        section = data.get(part) if isinstance(data, dict) else None
        if isinstance(section, dict) and isinstance(section.get(field), str):
            figures[f'{part}.{field}'] = _FIGURES.findall(section[field])
            section[field] = ''
    packed = json.dumps([data, figures], sort_keys=True, ensure_ascii=False)
    return 'substance:' + hashlib.sha256(packed.encode()).hexdigest()


def approvals_of(db, local_id: str, key: str, answer: str) -> list:
    """The distinct reviewers who released LOCAL_ID's current substance (substance_sha), or its exact text before 2026-11-04 (the
    approvals table's answer_sha)."""
    db.execute('CREATE TABLE IF NOT EXISTS review_approvals (local_id TEXT NOT NULL, key TEXT NOT NULL, who TEXT NOT NULL, answer_sha TEXT NOT NULL, '
               'note TEXT, at_ms INTEGER NOT NULL, PRIMARY KEY (local_id, who, answer_sha))')
    sha = hashlib.sha256((answer or '').encode()).hexdigest()
    return [w for (w,) in db.execute('SELECT DISTINCT who FROM review_approvals WHERE local_id = ? AND key = ? AND answer_sha IN (?, ?)',
                                     (local_id, key, sha, substance_sha(answer)))]


def record_approvals(run, rows, reviewed, note) -> list:
    """Records each hand row's release as an approval of its current text; returns [(local_id, key, approvals)] for the rows still short of
    REQUIRED_APPROVALS (they stay held). A model answer (not a hand answer) keeps the one-reviewer release."""
    who_of = {r[0]: r[4] for r in reviewed}
    waiting = []
    with run.db:
        for row in rows:
            local_id, key, answer = row[0], row[2], row[9]
            if not str(local_id).startswith('hand-') or not who_of.get(local_id):
                continue
            approvals_of(run.db, local_id, key, answer)
            sha = substance_sha(answer)
            run.db.execute('INSERT OR IGNORE INTO review_approvals VALUES (?, ?, ?, ?, ?, ?)', (local_id, key, who_of[local_id], sha, note[:2000], now_ms()))
            have, need = len(approvals_of(run.db, local_id, key, answer)), required_approvals(local_id, run.db)
            if have < need:
                run.db.execute("UPDATE ai_batch_review SET note = ? WHERE local_id = ? AND key = ?",
                               (f'approved {have} of {need} (by {who_of[local_id]}): {note}'[:4000], local_id, key))
                waiting.append((local_id, key, have, need))
    return waiting


def replace_sentences(answer_text, replacements):
    """The answer with summary text replaced as a reviewer words it: [(old, new)], each old text found exactly once across
    the summaries (an error otherwise, so nothing is changed by halves)."""
    answer = json.loads(answer_text)
    for old, new in replacements:
        places = [(part, field) for part, field in claim_check.ANSWER_SUMMARIES.values() if old in ((answer.get(part) or {}).get(field) or '')]
        if len(places) != 1 or ((answer[places[0][0]][places[0][1]]).count(old) != 1):
            raise SystemExit(f'Replace: "{old[:80]}" must appear exactly once in the summaries (found in {len(places)}).')
        part, field = places[0]
        answer[part][field] = answer[part][field].replace(old, new)
    return json.dumps(answer, ensure_ascii=False)


# The review numbers a reviewer can set from the page that states them (2026-10-06: Waters' sub-ratings had been copied
# from one review's own marks, not the page's averages): a number, or null; '@N' names the page (review_numbers_source).
REVIEW_NUMBERS = frozenset({'review_rating', 'rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security',
                            'rating_management', 'rating_culture', 'rating_career', 'recommend_pct', 'ceo_approval_pct'})


def _layer_levels(question):
    """2026-11-01 (Cookeville Regional, 18 fix attempts then a rewrite; 14 refusals "has no levels to check it against here"): the levels of
    a type's own purpose question (purpose_hospital_or_health_system and its kin) are not in hand_score.X_LEVELS; the layer names them
    (server/prompts/company_ai_v8/layer.json, labels.questions.QUESTION.names), as `hand_score.py add` accepts them. () when the layer has none."""
    try:
        layer = json.loads((Path(__file__).resolve().parent.parent / 'server' / 'prompts' / 'company_ai_v8' / 'layer.json').read_text())
        return tuple((layer.get('labels', {}).get('questions', {}).get(question) or {}).get('names') or ())
    except (OSError, ValueError):
        return ()


def set_type_fact(answer, setting, items=None):
    """One `x.QUESTION=LEVEL@N` setting (a type fact: labour_relations, entity_kind, matter_tie, job_kind and the layer's
    other hand-read questions), validated as `hand_score.py add` validates its `x:` line (2026-10-18: reviewers had to leave
    these flagged, fix could not set them). '@0' records the question's default uncited (only its default, as add allows);
    '@-' or a bare '-' as the level removes the answer and its citation. `items` ({n: item}) checks the cited item exists
    and sits in a section the question may cite. Returns (field, old level, new level)."""
    import hand_score   # imports this module: loaded only when a type fact is set
    target, _, value = setting.partition('=')
    question = target.strip().partition('.')[2]
    value, _, source = value.strip().partition('@')
    if question not in hand_score.LAYER_FIELDS:
        raise SystemExit(f'Set: x.{question} isn\'t one of the layer\'s hand-read questions.')
    levels = hand_score.X_LEVELS.get(question) or _layer_levels(question)
    if not levels:
        raise SystemExit(f'Set: x.{question} has no levels to check it against here; re-add the answer with hand_score.py add.')
    part = answer.setdefault('rubric', {}).setdefault('impact', {})
    old = part.get(question)
    if value == '-' or source == '-':
        part.pop(question, None)
        part.pop(f'{question}_source', None)
        return (f'x.{question}', old, None)
    if value not in levels:
        raise SystemExit(f'Set: x.{question}={value} isn\'t one of its levels: {" ".join(levels)}.')
    if not source.isdigit():
        raise SystemExit(f'Set: x.{question} needs the item that settles it (@N), or @0 with its default {hand_score.X_DEFAULTS.get(question)} (4.3).')
    if source == '0':
        if question == 'staffing_placement':
            pass   # its 4.3 default is a reading of its own ad titles: the level given is recorded, uncited
        elif value != hand_score.X_DEFAULTS.get(question):
            raise SystemExit(f'Set: x.{question}={value}@0: with no item, {question} takes its default {hand_score.X_DEFAULTS.get(question)} (4.3).')
        part[question] = value
        part.pop(f'{question}_source', None)
        return (f'x.{question}', old, f'{value}@0')
    n = int(source)
    if items is not None:
        if n not in items:
            raise SystemExit(f'Set: x.{question}@{n}: item {n} isn\'t in the evidence.')
        allowed = hand_score._type_sections() + hand_score.X_SECTIONS.get(question, ())
        if not str(items[n].get('section') or '').startswith(allowed):
            raise SystemExit(f'Set: x.{question}@{n}: item {n} is in "{items[n].get("section")}"; cite one from {", ".join(allowed)} (4.1).')
    part[question] = value
    part[f'{question}_source'] = n
    return (f'x.{question}', old, f'{value}@{n}')


LEGAL_DISMISSED = 'dismissed_or_cleared'   # hand_score.DISMISSED: a hand answer's legal status beyond the scorecard's scale


def set_answers(answer_text, settings, items=None):
    """The answer with scorecard answers set as the reviewer settled them from the evidence (2026-10-05: a level one step
    off, which `unset` could only send to the fallback and a re-ask would ask the whole answer again for): each
    'score.question=level', a level of that question, with '@N' for the evidence item it rests on ('@-' clears the
    citation). A list's item is set one at a time: 'score.list=item@N' re-cites it (or adds it), 'item@-' drops it, the
    rest of the list as it was (2026-10-05: a theme recurring on other pages than the one cited could only go with its
    whole list). A review number (REVIEW_NUMBERS) takes a number or null, '@N' naming the page it comes from. Returns
    (answer text, [(score.question, old level, new level)])."""
    answer = json.loads(answer_text)
    levels = {(score, q['key']): [level[0] for level in q['levels']] for score, items in claim_check.SC.RUBRIC.items() for q in items}
    if claim_check.SC.GRAVITY:   # the Seriousness meter's answer, stored beside the legal answers
        levels[('audit', claim_check.SC.GRAVITY['question'])] = [level[0] for level in claim_check.SC.GRAVITY['levels']]
    if scorecard_v11.ADOPTED:   # v11's questions v10 hasn't (2026-10-07: Deloitte's harmful business couldn't be settled)
        levels.update({(q['owner'], q['key']): [level['name'] for level in q['levels']] for q in scorecard_v11.medal_questions()})
        key, harmful = scorecard_v11.HARMFUL_BUSINESS
        levels[('impact', key)] = [name for name, _ in harmful]
        key, _, _, governance = scorecard_v11.GOVERNANCE
        levels[('audit', key)] = [name for name, *_ in governance]
    lists = {(score, key): [item[0] for item in items] for score, entries in claim_check.SC.LISTS.items() for key, _, items, _ in entries}
    changed = []
    for setting in settings:
        target, _, value = setting.partition('=')
        score, _, question = target.strip().partition('.')
        if score == 'x':   # a type fact (hand_score.py add's `x:` line), stored beside impact's answers
            changed.append(set_type_fact(answer, setting, items))
            continue
        if question.endswith('_fact') and (score, question[:-len('_fact')]) in levels:
            # A medal's counted fact, worded from the item the medal now cites (2026-10-08: World Vision's philanthropy
            # medal moved from a network member's Charity Navigator stars to its own 501(c)(3) record, and the tray would
            # have shown the stars beside it). All the text after '=' is the fact.
            part = answer.setdefault('rubric', {}).setdefault(score, {})
            changed.append((f'{score}.{question}', part.get(question), value.strip()))
            part[question] = value.strip()
            continue
        if target.strip() == 'tags':
            # 2026-10-29 (rv-batch29, Cintas: a missing `tags: unionised@136` forced a full re-record because fix had no way to
            # write a tag): 'tags=NAME@N' adds or re-cites a tag, 'tags=NAME@-' drops it; NAME one of the scorecard's tag names.
            name, _, source = value.strip().partition('@')
            name = claim_check.SC.TAG_MERGED_INTO.get(name, name)
            if name not in claim_check.SC.TAG_NAMES or not (source == '-' or source.isdigit()):
                raise SystemExit(f'Set: "{setting}" must be tags=NAME@N (add or re-cite it) or NAME@- (drop it), NAME one of '
                                 f'{", ".join(claim_check.SC.TAG_NAMES)}.')
            entries = [t for t in answer.setdefault('rubric', {}).get('tags') or [] if isinstance(t, dict)]
            old = next((t.get('source') for t in entries if t.get('tag') == name), None)
            if source == '-':
                answer['rubric']['tags'] = [t for t in entries if t.get('tag') != name]
            elif any(t.get('tag') == name for t in entries):
                answer['rubric']['tags'] = [{**t, 'source': int(source)} if t.get('tag') == name else t for t in entries]
            else:
                answer['rubric']['tags'] = entries + [{'tag': name, 'source': int(source)}]
            changed.append((f'tags.{name}', '-' if old is None else f'@{old}', 'dropped' if source == '-' else f'@{source}'))
            continue
        value, _, source = value.strip().partition('@')
        if (score, question) in lists:
            if value not in lists[(score, question)] or not (source == '-' or source.isdigit()):
                raise SystemExit(f'Set: "{setting}" must be score.list=item@N (re-cite or add it) or item@- (drop it), the item one of '
                                 f'{", ".join(lists[(score, question)])}.')
            part = answer.setdefault('rubric', {}).setdefault(score, {})
            entries = [entry for entry in part.get(question) or [] if isinstance(entry, dict)]
            old = next((entry.get('source') for entry in entries if entry.get('item') == value), None)
            if source == '-':
                part[question] = [entry for entry in entries if entry.get('item') != value]
            elif any(entry.get('item') == value for entry in entries):
                part[question] = [{**entry, 'source': int(source)} if entry.get('item') == value else entry for entry in entries]
            else:
                part[question] = entries + [{'item': value, 'source': int(source)}]
            changed.append((f'{score}.{question}.{value}', '-' if old is None else f'@{old}', 'dropped' if source == '-' else f'@{source}'))
            continue
        if score == 'qualityOfLife' and question in REVIEW_NUMBERS:
            try:
                number = None if value == 'null' else float(value)
            except ValueError:
                raise SystemExit(f'Set: "{setting}" must be qualityOfLife.{question}=<number or null>[@N].')
            if source not in ('', '-') and not source.isdigit():
                raise SystemExit(f'Set: "{setting}": the source must be @N.')
            part = answer.setdefault('rubric', {}).setdefault(score, {})
            changed.append((f'{score}.{question}', part.get(question), number))
            part[question] = number
            if source.isdigit():
                part['review_numbers_source'] = int(source)
            continue
        if (score, question) == ('audit', 'legal_status') and value == LEGAL_DISMISSED:
            # Review follow-ups (2026-10-24, review lead 6): the hand answers' dismissed status (hand_score.DISMISSED, 9.33.0): stored as the
            # scorecard's `alleged_or_pending` with the truth in impact.legal_outcome, as `add` stores it.
            if not source.isdigit():
                raise SystemExit(f'Set: "{setting}" needs the item that shows the dismissal, verdict or withdrawal (@N).')
            part = answer.setdefault('rubric', {}).setdefault('audit', {})
            impact = answer['rubric'].setdefault('impact', {})
            changed.append(('audit.legal_status', impact.get('legal_outcome') or part.get('legal_status'), LEGAL_DISMISSED))
            part['legal_status'], part['legal_status' + claim_check.SC.SOURCE_SUFFIX] = 'alleged_or_pending', int(source)
            impact['legal_outcome'], impact['legal_outcome_source'] = LEGAL_DISMISSED, int(source)
            continue
        if (score, question) == ('audit', 'legal_status'):
            impact = answer.setdefault('rubric', {}).setdefault('impact', {})
            impact.pop('legal_outcome', None)
            impact.pop('legal_outcome_source', None)
        # 2026-10-31: a qualityOfLife answer whose default is `unknown` (sentiment, treatment ...) can be sent back to it, as the compact's
        # `sent=unknown` already can (reviewers wrote "the fix cannot set it to unknown" and reasked); its citation goes with it.
        if (score, question) == ('qualityOfLife', 'review_numbers') and value.strip() in ('-', 'none', 'null'):
            # 2026-11-01 (reviewers: "fix cannot take the ratings out"): every review number, the sentiment and the page(s) they came from go
            # together; the summary sentences that give them are dropped with --drop.
            part = answer.setdefault('rubric', {}).setdefault('qualityOfLife', {})
            changed.append(('qualityOfLife.review_numbers', {k: part.get(k) for k in sorted(REVIEW_NUMBERS) if part.get(k) is not None} or None, 'removed'))
            for k in REVIEW_NUMBERS:
                part[k] = None
            part['overall_sentiment'] = 'unknown'
            for k in ('review_numbers_source', 'sub_ratings_source', 'overall_sentiment_source', 'review_rating_source'):
                part.pop(k, None)
            continue
        if value == 'unknown' and (score, question) == ('audit', 'organisation_size'):
            # 2026-11-01 (53 rewrite notes: "the size cannot be removed by fix"): a size no item of the employer's own supports is sent
            # back to unknown (manual 2.31.16 accepts a missing size); its citation and staff count go with it.
            part = answer.setdefault('rubric', {}).setdefault('audit', {})
            changed.append((f'{score}.{question}', part.get(question), 'unknown'))
            part[question] = 'unknown'
            part.pop(question + claim_check.SC.SOURCE_SUFFIX, None)
            part.pop('staff_count', None)
            continue
        if value == 'unknown' and score == 'qualityOfLife' and question in ('overall_sentiment', 'compensation', 'benefits', 'work_life_balance', 'treatment', 'physical_safety', 'interview_experience'):
            levels[(score, question)] = list(levels.get((score, question), [])) + ['unknown']
            source = '-'
        if value not in levels.get((score, question), ()) or (source not in ('', '-') and not source.isdigit()):
            raise SystemExit(f'Set: "{setting}" must be score.question=level[@N], the level one of '
                             f'{", ".join(levels.get((score, question), [])) or "(no such question)"}.')
        part = answer.setdefault('rubric', {}).setdefault(score, {})
        changed.append((f'{score}.{question}', part.get(question), value))
        part[question] = value
        if source == '-':
            part.pop(question + claim_check.SC.SOURCE_SUFFIX, None)
        elif source:
            part[question + claim_check.SC.SOURCE_SUFFIX] = int(source)
    return json.dumps(answer, ensure_ascii=False), changed


class NotInCompact(Exception):
    """A fix that can't be written into a hand answer's tracked compact (compact_after_fix)."""


def _flexible(text):
    """A pattern for text as a summary stores it ('one space between words'), matching the compact's line breaks too."""
    return r'\s+'.join(re.escape(word) for word in text.split())


def _body_replace(compact, old, new, absent_ok=False):
    head, sep, body = compact.partition('\n## ')
    found = list(re.finditer(_flexible(old), body))
    if not found and absent_ok:   # 2026-10-31: a dropped sentence the compact never held (code wrote it) has nothing to drop there
        return compact
    if len(found) != 1:
        raise NotInCompact(f'"{old[:80]}" is found {len(found)} times in the tracked compact\'s summaries, not once')
    m = found[0]
    if not new:   # a dropped sentence takes one space beside it with it
        start, end = m.start(), m.end()
        if end < len(body) and body[end] == ' ':
            end += 1
        elif start > 0 and body[start - 1] == ' ':
            start -= 1
        return head + sep + body[:start] + body[end:]
    return head + sep + body[:m.start()] + new + body[m.end():]


def _token_set(compact, tag, names, token, create=True):
    """The compact with the `tag:` line's token for any of NAMES replaced by TOKEN (None removes it), or TOKEN added."""
    head, sep, body = compact.partition('\n## ')
    lines = head.split('\n')
    pattern = re.compile(r'(?<![a-z_])(?:' + '|'.join(re.escape(n) for n in names) + r')=[a-z0-9_.\-]+(?:@\d+)?(?:"[^"]*")?')
    hits = [i for i, line in enumerate(lines) if line.startswith(tag + ':') and pattern.search(line.partition(':')[2])]
    if hits:
        i = hits[0]
        t, _, rest = lines[i].partition(':')
        rest = pattern.sub(token or '', rest, count=1)
        lines[i] = t + ': ' + ' '.join(rest.split())
    elif token:
        if not create:
            raise NotInCompact(f'{tag}: holds no {names[0]}')
        hit = next((i for i, line in enumerate(lines) if line.startswith(tag + ':')), None)
        if hit is None:
            at = next((i for i, line in enumerate(lines) if line.startswith(('helped:', 'notme:'))), len(lines))
            lines.insert(at, f'{tag}: {token}')
        else:
            lines[hit] = lines[hit].rstrip() + ' ' + token
    return '\n'.join(lines) + sep + body


def _token_now(compact, tag, names):
    head = compact.partition('\n## ')[0]
    for line in head.split('\n'):
        if line.startswith(tag + ':'):
            m = re.search(r'(?<![a-z_])(?:' + '|'.join(re.escape(n) for n in names) + r')=([a-z0-9_.\-]+)(?:@(\d+))?(?:"([^"]*)")?', line.partition(':')[2])
            if m:
                return m.group(1), m.group(2), m.group(3)
    return None


COMPACT_TAGS = {'audit': 'audit', 'qualityOfLife': 'qol', 'impact': 'impact'}
COMPACT_LISTS = {('qualityOfLife', 'complaint_themes'): 'complain', ('qualityOfLife', 'praise_themes'): 'praise'}


def renumber_support(before, after):
    """2026-10-27 (rv-batch12: 14 of 48 reviewers' fixes were refused because dropping or rewording a summary sentence left the support
    lines numbered for the old sentences, so each became a full re-record): the support lines of AFTER renumbered to its sentences. The
    old and new sentences of each summary are aligned in order (difflib); a support line moves to its sentence's new number, and is
    removed when its sentence was dropped or no longer cites its item. No excerpt is written or changed."""
    import difflib
    import hand_claim_checks as hcc
    import hand_score as hs
    old = hcc.numbered_sentences(hs.parse_compact(before)[1])
    new = hcc.numbered_sentences(hs.parse_compact(after)[1])
    mapping = {}
    for name in hcc.SUMMARY_NAMES:
        a = [(s, sentence) for s, n, sentence, _c in old if n == name]
        b = [(s, sentence) for s, n, sentence, _c in new if n == name]
        matcher = difflib.SequenceMatcher(a=[x[1] for x in a], b=[x[1] for x in b], autojunk=False)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            if op in ('equal', 'replace'):
                for k in range(min(i2 - i1, j2 - j1)):
                    mapping[a[i1 + k][0]] = b[j1 + k][0]
    cites = {s: set(c) for s, _n, _sentence, c in new}
    head, sep, body = after.partition('\n## ')
    lines = []
    for line in head.split('\n'):
        m = re.match(r'^support:\s*S(\d+)\s+\[(\d+)\](.*)$', line)
        if m:
            target = mapping.get(int(m.group(1)))
            if target is None or int(m.group(2)) not in cites.get(target, set()):
                continue
            line = f'support: S{target} [{m.group(2)}]{m.group(3)}'
        lines.append(line)
    return '\n'.join(lines) + sep + body


def compact_after_fix(compact, removed=(), replace=(), settings=(), considered=(), helped=None, chips=None, adds=()):
    """9.100.4 (the review lead, 2026-10-22): a `fix` of a hand answer written into its tracked compact
    (experiments/hand_answers/pipeline_hand.jsonl), so a later re-record starts from the fixed answer (Inova's treat fix and
    Ivy Tech's gravity re-cite were undone by re-records from the stored compact). Takes the summary sentences dropped
    (chosen_drops' `summary` claims), the reviewer's replacements and settings; raises NotInCompact for what has no place
    in the compact form (an answer sent back to its fallback, a text not found once), and the fix is then refused."""
    import hand_score as hs
    medal_names = {k for k, *_ in impact_call.questions()}
    before = compact
    for claim in removed:
        if claim['kind'] != 'summary':
            raise NotInCompact(f"{claim['score']}.{claim.get('key')} sent back to its fallback: a hand answer's level is changed with --set "
                               f"{claim['score']}.{claim.get('key')}=LEVEL@N, or removed with --set {claim['score']}.{claim.get('key')}=unknown@- "
                               f"(a medal: =none_found; a type fact: x.QUESTION=-), not with --drop")
        compact = _body_replace(compact, claim['claim'], '', absent_ok=True)
    for old, new in replace:
        compact = _body_replace(compact, old, new)
    if removed or replace:
        compact = renumber_support(before, compact)   # 2026-10-27: the support lines follow their sentences
        compact = _consider_uncited(before, compact)   # 2026-11-01: an item whose only citing sentence went is listed as considered
    for entry in considered:
        compact = _considered_set(compact, entry)
    for spec in adds:
        compact = _add_sentence(compact, spec)
    if helped:
        compact = _helped_set(compact, helped)
    if chips:
        compact = _chips_set(compact, chips)
    for setting in settings:
        target, _, value = setting.partition('=')
        score, _, question = target.strip().partition('.')
        value = value.strip()
        if score == 'x':
            level, _, source = value.partition('@')
            compact = _token_set(compact, 'x', [question], None if '-' in (level, source) else (f'{question}={level}@{source}' if source else f'{question}={level}'))
            continue
        if question.endswith('_fact') and question[:-5] in medal_names:
            medal = question[:-5]
            now = _token_now(compact, 'medals', [medal])
            if not now:
                raise NotInCompact(f'medals: holds no {medal} for its fact')
            if '"' in value:
                raise NotInCompact(f'{medal}\'s fact holds a double quote')
            compact = _token_set(compact, 'medals', [medal], f'{medal}={now[0]}' + (f'@{now[1]}' if now[1] else '') + f'"{value}"')
            continue
        level, _, source = value.partition('@')
        if score == 'impact' and question in medal_names and level == 'none_found' and question not in scorecard_v11.UPPER:
            # 2026-10-27 (rv-batch13: Bivacor's manual reach beside its helped: count): the medal goes from the medals line, and
            # the fixed compact's build derives it again where code derives it (_fix copies the built level into the answer)
            compact = _token_set(compact, 'medals', [question], None)
            continue
        if (score, question) in COMPACT_LISTS or target.strip() == 'tags':
            # 2026-10-29 (Cintas): 'tags=NAME@N' edits the compact's `tags:` head line the way the theme lists are edited
            tag = 'tags' if target.strip() == 'tags' else COMPACT_LISTS[(score, question)]
            head, sep, body = compact.partition('\n## ')
            lines = head.split('\n')
            hit = next((i for i, line in enumerate(lines) if line.startswith(tag + ':')), None)
            items = re.findall(r'([a-z_]+)@(\d+)', lines[hit].partition(':')[2]) if hit is not None else []
            if source == '-':
                items = [(i, n) for i, n in items if i != level]
            elif any(i == level for i, _ in items):
                items = [(i, source if i == level else n) for i, n in items]
            else:
                items.append((level, source))
            line = f"{tag}: {' '.join(f'{i}@{n}' for i, n in items)}" if items else None
            if hit is None and line:
                at = next((i for i, l in enumerate(lines) if l.startswith(('helped:', 'notme:'))), len(lines))
                lines.insert(at, line)
            elif hit is not None:
                if line:
                    lines[hit] = line
                else:
                    del lines[hit]
            compact = '\n'.join(lines) + sep + body
            continue
        if score == 'impact' and question in medal_names and not (question in scorecard_v11.UPPER and level not in scorecard_v11.UPPER[question]):
            tag, names = 'medals', [question]
            if question in scorecard_v11.UPPER:   # a top level replaces the impact line's harm or environment level
                compact = _token_set(compact, 'impact', [question] + [a for a, full in hs.ALIASES['impact'].items() if full == question], None)
        elif score in COMPACT_TAGS:
            tag = COMPACT_TAGS[score]
            names = [question] + [alias for alias, full in hs.ALIASES.get(score, {}).items() if full == question]
        else:
            raise NotInCompact(f'{setting} has no place in the compact form')
        if (score, question) == ('qualityOfLife', 'review_numbers') and value in ('-', 'none', 'null'):
            for token in ('rate', 'wlbr', 'payr', 'secr', 'mgmtr', 'cultr', 'carr', 'rec', 'ceo', 'nsrc', 'subsrc', 'sent'):
                compact = _token_set(compact, 'qol', [token] + [full for alias, full in hs.ALIASES['qualityOfLife'].items() if alias == token], None)
            continue
        if (score, question) == ('audit', 'organisation_size') and level == 'unknown':
            compact = _token_set(compact, 'audit', names, None)   # the size token goes: a missing size is accepted (manual 2.31.16)
            continue
        if score == 'qualityOfLife' and question in REVIEW_NUMBERS:
            compact = _token_set(compact, tag, names, None if level == 'null' else f'{names[-1]}={level}')
            if source.isdigit():
                compact = _token_set(compact, 'qol', ['nsrc', 'review_numbers_source'], f'nsrc={source}')
            continue
        if score == 'impact' and question in scorecard_v11.UPPER and tag == 'impact':
            # Review follow-ups (2026-10-24, review lead 6): harm to the people served and the environment below their top (medal) levels are the
            # impact line's `harm=` and `env=` (Bethany Medical's harm fix had been mapped to a medal and refused); the
            # question's medal token, if any, goes.
            compact = _token_set(compact, 'medals', [question], None)
        now = _token_now(compact, tag, names)
        if source == '-':
            n = ''
        elif source:
            n = source
        else:
            n = (now[1] or '') if now else ''
        fact = f'"{now[2]}"' if tag == 'medals' and now and now[2] else ''
        compact = _token_set(compact, tag, names, f'{names[-1]}={level}' + (f'@{n}' if n else '') + fact)
    return compact


def _chips_set(compact, value):
    """2026-11-01 (43 reviewer rewrites: "chips cannot be changed by fix"): the compact with its `chips:` line replaced by VALUE (category names
    from chips.CATEGORIES, padded with none), or added; the values are checked as add checks them."""
    import chips as chips_mod
    values = [v for v in str(value).replace(',', ' ').split() if v]
    problems = chips_mod.problems(values)
    if problems:
        raise NotInCompact(f'--chips "{str(value)[:80]}": ' + '; '.join(str(x) for x in problems)[:300])
    head, sep, body = compact.partition('\n## ')
    lines = head.split('\n')
    hit = next((i for i, line in enumerate(lines) if line.startswith('chips:')), None)
    line = 'chips: ' + ' '.join(values)
    if hit is None:
        lines.insert(next((i for i, l in enumerate(lines) if l.startswith(('helped:', 'notme:'))), len(lines)), line)
    else:
        lines[hit] = line
    return '\n'.join(lines) + sep + body


def _helped_set(compact, value):
    """2026-10-31 (the owner: lower the reask share): the compact with its `helped:` line replaced by VALUE (`N UNIT@ITEM"what" scope=whole`,
    `unknown` or `none`), or added. The line is checked as add checks it; the stored answer's Reach follows from the rebuilt compact."""
    import hand_score as hs
    value = ' '.join(str(value).split())
    parsed, problems = hs.parse_helped([value])
    if problems or parsed is None:
        raise NotInCompact(f'--helped "{value[:80]}": ' + '; '.join(problems or ['not a helped line']))
    head, sep, body = compact.partition('\n## ')
    lines = head.split('\n')
    hit = next((i for i, line in enumerate(lines) if line.startswith('helped:')), None)
    if hit is None:
        lines.insert(next((i for i, l in enumerate(lines) if l.startswith('notme:')), len(lines)), f'helped: {value}')
    else:
        lines[hit] = f'helped: {value}'
    return '\n'.join(lines) + sep + body


def _consider_uncited(before, after):
    """2026-11-01 (the commonest refused fix, 5 of 47 attempts: "[N] is a serious matter the answer neither cites nor considers"): when a
    reviewer's drop or replacement leaves an item that the answer cited before cited by nothing now, the item is listed in the `considered:`
    line as dropped in review, so the sentence that could not be verified can go without a re-record. Add's checks still run on the result."""
    import hand_claim_checks as hcc
    import hand_score as hs
    notme = hs.notme_numbers(after)[0]
    gone = hcc.cited_numbers(before, notme) - hcc.cited_numbers(after, notme)
    if not gone:
        return after
    head = after.partition('\n## ')[0]
    have = set()
    for line in head.split('\n'):
        if line.startswith('considered:'):
            have |= {int(e.strip().split(' ', 1)[0]) for e in line.partition(':')[2].split(';') if e.strip().split(' ', 1)[0].isdigit()}
    for n in sorted(gone - have):
        after = _considered_set(after, f'{n} immaterial dropped in review, the sentence citing it could not be verified')
    return after


def _add_sentence(compact, spec):
    """2026-11-01 (the commonest thing reviewers said a fix could not do: "fix cannot add the sentence or its support line"): SPEC is
    "SUMMARY::SENTENCE [N].::EXCERPT", SUMMARY audit, impact or qol, the sentence citing one item N, EXCERPT words copied exactly from item N
    (4 to 40 words: the support line). The sentence goes at the end of the summary, the support lines of the later sentences are renumbered, and the
    new support line is written; add's checks run on the result (copying, the excerpt as an exact substring, the sentence's figures and names)."""
    import hand_claim_checks as hcc
    import hand_score as hs
    parts = [x.strip() for x in str(spec).split('::')]
    if len(parts) != 3 or parts[0] not in hcc.SUMMARY_NAMES:
        raise NotInCompact(f'--add "{str(spec)[:60]}" must be "audit|impact|qol::SENTENCE [N].::EXCERPT"')
    name, sentence, excerpt = parts
    cites = sorted(set(re.findall(r'\[(\d+)\]', sentence)))
    if len(cites) != 1 or not sentence.rstrip().endswith(('.', '!', '?')) or '\n' in sentence or '"' in excerpt:
        raise NotInCompact(f'--add: the sentence must cite exactly one item as [N], end with a full stop, and the excerpt carry no double quote: "{sentence[:70]}"')
    head, sep, body = compact.partition('\n## ')
    sections = re.split(r'(?m)^## ', sep + body)   # ['', 'audit\n...', 'impact\n...', 'qol\n...']
    for i, section in enumerate(sections):
        if section.split('\n', 1)[0].strip() == name:
            sections[i] = section.rstrip('\n') + ' ' + sentence.strip() + '\n'
            break
    else:
        raise NotInCompact(f'--add: the answer has no "## {name}" summary to add to')
    rebuilt = head + '\n' + ''.join(('## ' + sec) if sec else '' for sec in sections).rstrip('\n')
    rebuilt = renumber_support(compact, rebuilt)
    numbered = hcc.numbered_sentences(hs.parse_compact(rebuilt)[1])
    number = next((n for n, nm, sent, _c in reversed(numbered) if nm == name and sent.strip() == sentence.strip()), None)
    if number is None:
        raise NotInCompact(f'--add: the sentence could not be placed in the {name} summary: "{sentence[:70]}"')
    hd, sp, bd = rebuilt.partition('\n## ')
    lines = hd.split('\n')
    at = max([i for i, line in enumerate(lines) if line.startswith('support:')], default=None)
    at = (at + 1) if at is not None else next((i for i, line in enumerate(lines) if line.startswith(('notme:', 'considered:'))), len(lines))
    lines.insert(at, f'support: S{number} [{cites[0]}] "{excerpt}"')
    return '\n'.join(lines) + sp + bd


def _considered_set(compact, entry):
    """The compact with the `considered:` entry for entry's item replaced, or added (2026-10-27: a reviewer's --considered)."""
    number, _, reason = entry.strip().partition(' ')
    reason = reason.replace(';', ',')   # 2026-11-01 (5 refused attempts): a semicolon separates entries in the line, so a reason's own becomes a comma
    if number.isdigit() and reason.strip() == '-':   # 2026-10-31: "N -" removes item N's entry, so the item is judged on its merits (cited, with the legal lines set)
        head, sep, body = compact.partition('\n## ')
        lines = head.split('\n')
        hit = next((i for i, line in enumerate(lines) if line.startswith('considered:')), None)
        entries = [e.strip() for e in lines[hit].partition(':')[2].split(';') if e.strip()] if hit is not None else []
        kept = [e for e in entries if e.split(' ', 1)[0] != number]
        if len(kept) == len(entries):
            raise NotInCompact(f'--considered "{number} -": item {number} has no considered: entry')
        if kept:
            lines[hit] = 'considered: ' + '; '.join(kept)
        else:
            del lines[hit]
        return '\n'.join(lines) + sep + body
    if not number.isdigit() or not reason.strip() or ';' in reason:
        raise NotInCompact(f'--considered "{entry[:80]}" must be "N REASON" with no semicolon')
    head, sep, body = compact.partition('\n## ')
    lines = head.split('\n')
    hit = next((i for i, line in enumerate(lines) if line.startswith('considered:')), None)
    entries = [e.strip() for e in lines[hit].partition(':')[2].split(';') if e.strip()] if hit is not None else []
    new = f'{number} {reason.strip()}'
    at = next((i for i, e in enumerate(entries) if e.split(' ', 1)[0] == number), None)
    if at is None:
        entries.append(new)
    else:
        entries[at] = new
    line = 'considered: ' + '; '.join(entries)
    if hit is None:
        lines.insert(next((i for i, l in enumerate(lines) if l.startswith('notme:')), len(lines)), line)
    else:
        lines[hit] = line
    return '\n'.join(lines) + sep + body


def set_staff(answer_text, staff, items):
    """The answer with audit.staff_count set to STAFF (0 removes it), when the item its size line cites states it and the size is
    not below it (as `add --staff` stores it; 2026-10-27: rv-batch13's reviewers could only reask an aggregator's or a wrong count)."""
    import hand_score as hs
    import number_levels as nl
    answer = json.loads(answer_text)
    audit = answer.setdefault('rubric', {}).setdefault('audit', {})
    if staff <= 0:
        print(f"staff_count {audit.pop('staff_count', None)} -> removed")
        return json.dumps(answer, ensure_ascii=False)
    n = audit.get('organisation_size' + claim_check.SC.SOURCE_SUFFIX)
    if not isinstance(n, int) or not hs.number_stated(staff, (items.get(n) or {}).get('text') or ''):
        raise SystemExit(f'--staff {staff:,}: the item the size line cites ({n}) does not state it; cite the item that states it with '
                         '--set audit.organisation_size=LEVEL@N first, or pass --staff 0 to remove the count. Nothing saved.')
    want, given = nl.size_for(staff), audit.get('organisation_size')
    if given in hs.SIZE_ORDER and hs.SIZE_ORDER.index(given) < hs.SIZE_ORDER.index(want):
        raise SystemExit(f'--staff {staff:,} is {want}, above size={given}: set --set audit.organisation_size={want}@{n} too. Nothing saved.')
    print(f"staff_count {audit.get('staff_count')} -> {staff:,} (item {n})")
    audit['staff_count'] = staff
    return json.dumps(answer, ensure_ascii=False)


def _add_problems(hs, key, compact, prompt):
    """The problems `hand_score.add`'s checks find in a compact (its refusal's lines), as a set; empty when it builds."""
    try:
        hs.build(key, compact, prompt)
    except SystemExit as error:
        lines = {line.strip() for line in str(error).split('\n')[1:] if line.strip()}
        return lines or {str(error).strip()}
    return set()


def tracked_hand_row(key, local_id, tracked=None):
    """The tracked row (pipeline_hand.jsonl) a held hand answer was recorded from: the key's latest row, when it is this
    answer's (same local_id) and holds a compact; else None (lost on 2026-10-17, or a newer row of another writer)."""
    import hand_score as hs
    rows = hs.ledger_rows(key, tracked, last_only=True)   # 2026-10-31: raw-bytes search, not a decode of the whole 250 MB ledger
    last = rows[0] if rows else None
    if last and last.get('local_id') == local_id and last.get('compact'):
        return last
    return None


FIX_ATTEMPTS = SERVER_DIR / 'cache' / 'fix_attempts.jsonl'
FIX_CODE = re.compile(r'\bFA-[0-9a-f]{5}\b')


def record_fix_attempt(session, key, outcome):
    """2026-11-01 (110 reasks in 6 h: only 16 show a fix was tried, 48 just say no fix can): every `fix` a session runs on a key leaves a
    code (FA-xxxxx, printed with its result, saved in FIX_ATTEMPTS) so a reviewer's reask can quote it."""
    code = 'FA-' + hashlib.sha1(f'{session}|{key}|{time.time()}|{secrets.token_hex(4)}'.encode()).hexdigest()[:5]
    try:
        FIX_ATTEMPTS.parent.mkdir(parents=True, exist_ok=True)
        with FIX_ATTEMPTS.open('a') as f:
            f.write(json.dumps({'code': code, 'session': session, 'key': key, 'outcome': str(outcome)[:240],
                                'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}) + '\n')
    except OSError:
        return ''
    return code


def fix_attempt_codes(session, key):
    """The codes of the fix attempts SESSION made on KEY."""
    if not FIX_ATTEMPTS.exists():
        return set()
    out = set()
    for line in FIX_ATTEMPTS.read_text().splitlines():
        if session in line and key in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get('session') == session and d.get('key') == key:
                out.add(d['code'])
    return out


def fix(key, *args, session='', note='', **kwargs):
    """_fix_run with an attempt code printed (and recorded) when a session runs it, whatever the result (2026-11-01)."""
    try:
        _fix_run(key, *args, session=session, note=note, **kwargs)
    except BaseException as error:
        if session:
            code = record_fix_attempt(session, key, error)
            if code:
                print(f'fix attempt {code} (refused or failed): quote it in a reask note if this finding cannot be fixed another way', file=sys.stderr)
        raise
    if session:
        code = record_fix_attempt(session, key, 'saved')
        if code:
            print(f'fix attempt {code} (saved)')


_BAND_RETRY = re.compile(r'qol: (wlb|treat|career)=\w+, but its ratings? \([\d.]+ out of 5\) set \w+ .*?give (wlb|treat|career)=(\w+)@(\d+), or leave it out')
_BAND_QUESTION = {'wlb': 'work_life_balance', 'treat': 'treatment', 'career': 'career_growth'}


def _band_retry(error, key, args, kwargs):
    """2026-11-01 (11 of 268 refused fixes in 4 hours, Life Care Centers and Auburn Community Hospital among them): a reviewer's
    qualityOfLife work_life_balance, treatment or career_growth level that differs from the band the review page's ratings set is
    refused with "give treat=poor@2, or leave it out (the code sets it)". The code sets that level whatever the reviewer writes, so the
    fix is run once more with the setting at the level and item the refusal names; the answer, medals and receipts are unchanged otherwise.
    Returns the keyword arguments for the second run, or None when the refusal is anything else."""
    m = _BAND_RETRY.search(str(error))
    if not m or m.group(1) != m.group(2):
        return None
    import inspect
    bound = inspect.signature(_fix).bind(key, *args, **kwargs)
    bound.apply_defaults()
    question = f'qualityOfLife.{_BAND_QUESTION[m.group(1)]}='
    settings = list(bound.arguments.get('settings') or ())
    hit = [i for i, text in enumerate(settings) if str(text).startswith(question)]
    if not hit:
        return None
    for i in hit:
        settings[i] = f'{question}{m.group(3)}@{m.group(4)}'
    bound.arguments['settings'] = tuple(settings)
    print(f"{key}: the review ratings set {m.group(1)}={m.group(3)} (item {m.group(4)}): the fix is run again with that level")
    return dict(bound.arguments)


def _fix_run(key, *args, session='', note='', **kwargs):
    """_fix, leaving a marker that stops `release` when it fails or refuses, and clearing it when it saves. `session` and `note`
    (2026-10-26, evidence_gateway.py): the note's receipts prove the items the fix settles or rewrites (its --set items and the
    summary sentences its --drop and --replace texts sit in; all of them with --rules) before anything is changed."""
    import inspect
    bound = inspect.signature(_fix).bind(key, *args, **kwargs)
    bound.apply_defaults()
    review = None
    if session:
        run = Run(large=False)
        rows = held_rows(run.db, {key})
        _gate(session, 'fix', [(row[0], row[2]) for row in rows[:1]])   # 2026-10-26: the role (evidence_gateway.authorise)
        if rows:
            local_id, answer_text = rows[0][0], rows[0][9]
            cited = fix_cited(answer_text, bound.arguments['drop'], bound.arguments['replace'], bound.arguments['settings'],
                              bound.arguments['rules'], bound.arguments['staff'], bound.arguments['considered'], bound.arguments.get('helped'), bound.arguments.get('adds') or ())
            problems, codes, who = _fix_receipts(key, local_id, answer_text, note, session, cited)
            if problems:
                raise SystemExit(f'{key}: not fixed: the receipts are missing or wrong (evidence_gateway.py):\n  ' + '\n  '.join(problems))
            review = (local_id, cited, codes, who)
    try:
        try:
            _fix(key, *args, **kwargs)
        except SystemExit as error:
            again = _band_retry(error, key, args, kwargs)
            if again is None:
                raise
            _fix(**again)
    except BaseException as error:
        FIX_FAILED_DIR.mkdir(parents=True, exist_ok=True)
        _fix_marker(key).write_text(f'{datetime.datetime.now().isoformat()} {key}: {error}\n')
        raise
    _fix_marker(key).unlink(missing_ok=True)
    if review:
        import evidence_gateway as eg
        local_id, cited, codes, who = review
        eg.store_review('fix', local_id, key, session, who, cited, codes)
    import run_log   # 2026-10-27 (safeguards J): the fix is a run action, under its session's run tag
    run_log.record('fix', session=session or None, key=key, local_id=review[0] if review else '', outcome='fixed')


def _fix_receipts(key, local_id, answer_text, note, session, cited):
    import evidence_gateway as eg
    problems, codes = eg.check_review('fix', key, session, note, cited)
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
    finally:
        db.close()
    return problems, codes, who


def fix_cited(answer_text, drop, replace, settings, rules, staff=None, considered=(), helped=None, adds=()):
    """The items a fix rests on: each --set item, the items of the summary sentences its --drop and --replace texts sit in, and
    every item the answer cites when --rules changes it (2026-10-26); the size item a --staff count is read from and each
    --considered item (2026-10-27)."""
    import evidence_gateway as eg
    if rules:
        return eg.cited_numbers(answer_text or '')
    cited = set()
    if helped and re.search(r'@(\d+)', helped):
        cited.add(int(re.search(r'@(\d+)', helped).group(1)))
    for spec in adds or ():   # 2026-11-01: the item an added sentence cites must be one the reviewer opened whole
        cited |= {int(n) for n in re.findall(r'\[(\d+)\]', str(spec).split('::')[1] if str(spec).count('::') >= 2 else '')}
    for entry in considered or ():
        number = entry.strip().split(' ', 1)[0]
        if number.isdigit():
            cited.add(int(number))
    if staff:
        size_item = (json.loads(answer_text or '{}').get('rubric', {}).get('audit') or {}).get('organisation_size' + claim_check.SC.SOURCE_SUFFIX)
        for setting in settings or ():
            if setting.startswith('audit.organisation_size=') and '@' in setting and setting.rpartition('@')[2].isdigit():
                size_item = int(setting.rpartition('@')[2])
        if isinstance(size_item, int):
            cited.add(size_item)
    for setting in settings or ():
        cited |= set(eg.cited_numbers(setting))
    needles = list(drop or ()) + [old for old, _new in (replace or ())]
    answer = json.loads(answer_text or '{}')
    for part, field in claim_check.ANSWER_SUMMARIES.values():
        text = str(((answer.get(part) or {}).get(field)) or '')
        for sentence in re.split(r'(?<=[.!?])\s+', text):
            if any(needle and needle in sentence for needle in needles):
                cited |= set(eg.cited_numbers(sentence))
    return sorted(cited)


def hand_prompt_for_settings(key, local_id, prompt, settings):
    """Review follow-ups (2026-10-24, review lead 6): a reviewer's `--set ...@N` on a held hand answer may cite an item an own search added to its
    work file after the answer was recorded (RL87's rs eden: refused, as the stored evidence lacks it). When the work file's
    evidence (less the answer's notme items) holds every stored item unchanged under the same number, plus the cited ones,
    the fix checks and stores against it, as a re-record would. Returns (prompt, widened)."""
    cited = {int(n) for setting in settings for n in re.findall(r'@(\d+)', setting.partition('=')[2])}
    stored = claim_check.evidence_items(prompt)
    if not cited - set(stored):
        return prompt, False
    import hand_score as hs
    try:
        work = hs.load_work(key)
    except (SystemExit, FileNotFoundError, KeyError, ValueError):
        return prompt, False
    tracked = tracked_hand_row(key, local_id)
    notme = hs.notme_numbers(tracked['compact'])[0] if tracked else set()
    wider = hs.without_items(work['prompt'], notme)
    items = claim_check.evidence_items(wider)
    same = all(n in items and (items[n].get('url'), items[n].get('text')) == (item.get('url'), item.get('text')) for n, item in stored.items())
    if not same or not cited <= set(items):
        return prompt, False
    return wider, True


WORD_FLOOR_PROBLEM = re.compile(r'^(?:audit|impact|qol) summary: \d+ words \(\d+-\d+ asked\)$')


def waive_word_floor(added, removed):
    """2026-10-31 (the owner: "it's ok if the reviewer drops sentences that it can't verify / aren't true"): when a fix drops sentences, a
    summary left under its word floor is no reason to refuse it (and send the whole answer back for a re-record). Returns the new
    problems without those floor lines; a fix that drops nothing keeps them."""
    if not removed:
        return set(added)
    return {problem for problem in added if not WORD_FLOOR_PROBLEM.match(problem)}


def _fix(key, drop=(), drop_failed=False, keep=(), unset=(), replace=(), rules=False, settings=(), staff=None, considered=(), helped=None, chips=None, adds=()):
    """For one held answer: applies our own data and filings and the completeness rules (`rules`: what reapply only lists
    for a large employer; its evidence gains own data's items), drops sentences (chosen_drops), replaces text as the
    reviewer words it (`replace`: [(old, new)]; the rules needing no model then run on the result), sets answers the
    reviewer settled (`settings`, set_answers), and writes again any summary that cuts too far (rewrite_cut_summaries: its
    new sentences checked and kept from denying a finding), keeping it held; prints the summaries to read before release."""
    run = Run(large=False)
    rows = held_rows(run.db, {key})
    if not rows:
        raise SystemExit('No answer held for review under that key.')
    local_id, task, key, name = rows[0][:4]
    prompt = rows[0][-1]
    if rules:
        measured = own_data.measure({key: (name, prompt)}).get(key)
        prompt, _ = own_data.add_evidence(prompt, measured)
        text, owned = own_data.apply(rows[0][-2], prompt)
        text, raised = completeness.apply(text, prompt, claim_check.own_site(prompt)[0] or name)
        text, renamed = claim_check.named_sources(text, prompt, name)
        print(f'{name}: own data and completeness: ' + ('; '.join(owned + [f"{c['question']} {c.get('from') or 'none'} -> {c['to']} ({c['kind']})" for c in raised]
                                                                    + [f'source named: "{old[:60]}" -> "{new[:60]}"' for old, new in renamed]) or 'no change'))
        with run.db:
            run.db.execute('UPDATE ai_batch_items SET answer = ?, prompt = ? WHERE local_id = ? AND task = ? AND key = ?', (text, prompt, local_id, task, key))
        rows = held_rows(run.db, {key})
    answer, removed = chosen_drops(run, rows[0], drop, drop_failed, keep, unset)
    if replace:
        answer = replace_sentences(answer, replace)
        failing = [c for c in claim_check.rule_failures(answer, prompt) if c['kind'] == 'summary' and any(n in c['claim'] for _, n in replace)]
        if failing:
            raise SystemExit('The replacement fails a rule needing no model: ' + '; '.join(f"{c['claim'][:80]} ({c['verdict']['reason'][:80]})" for c in failing))
    widened = False
    if settings and str(local_id).startswith('hand-'):
        prompt, widened = hand_prompt_for_settings(key, local_id, prompt, settings)
    if settings:
        answer, changed = set_answers(answer, settings, claim_check.evidence_items(prompt))
        print(f'{name}: set in review: ' + '; '.join(f'{question} {old} -> {new}' for question, old, new in changed))
        # An answer the reviewer settled isn't also dropped to its fallback (--drop-failed with --set on a failed answer
        # had reset the setting, 2026-10-06).
        settled = {question for question, _, _ in changed}
        settled |= {'impact.' + question[2:] for question in settled if question.startswith('x.')}   # a type fact's own claim
        removed = [claim for claim in removed if not (claim['kind'] == 'answer' and f"{claim['score']}.{claim['key']}" in settled)]
    new = claim_check.drop_claims(answer, removed)
    cut = claim_check.cut_too_far(answer, new, removed)
    if staff is not None:
        new = set_staff(new, staff, claim_check.evidence_items(prompt))
    # 9.100.4: a hand answer's fix goes into its tracked compact too (compact_after_fix), or is refused: a later re-record
    # starts from that compact and would undo it. With no tracked compact (lost on 2026-10-17) it is fixed in place.
    tracked = tracked_hand_row(key, local_id) if str(local_id).startswith('hand-') else None
    new_compact = None
    if (considered or helped or chips or adds) and not tracked:
        raise SystemExit(f'{name}: --considered, --helped, --chips and --add need the hand answer\'s tracked compact (the considered: line lives only there). Nothing saved.')
    if tracked:
        import hand_score as hs
        redo = ('Re-record it instead: `rl22.py get KEY` (or the tracked compact), edit, `hand_score.py add KEY FILE --who WRITER`. Nothing saved.')
        if rules:
            raise SystemExit(f"{name}: a hand answer's fix must reach its tracked compact, and --rules has no place in it. " + redo)
        if cut:   # 2026-10-31 (the owner): sentences the reviewer cannot verify may go however short the summary gets; it is not written again by a model
            print(f"{name}: dropped sentences leave a summary short ({', '.join(cut)}): allowed for a hand answer's fix")
        try:
            new_compact = compact_after_fix(tracked['compact'], removed, replace, settings, considered, helped, chips, adds)
        except NotInCompact as error:
            raise SystemExit(f"{name}: this fix can't be written into the hand answer's tracked compact ({error}). " + redo)
        # The fixed compact raises no problem of add's checks that the tracked one didn't already have (an older row can
        # fail a newer check, or lack backfills a re-record carries: those are the re-record's to settle).
        added = waive_word_floor(_add_problems(hs, key, new_compact, prompt) - _add_problems(hs, key, tracked['compact'], prompt), removed)
        if added:
            raise SystemExit(f"{name}: the tracked compact, fixed, fails add's checks: {'; '.join(sorted(added))[:400]}. " + redo)
        if helped:   # Reach (and its source and fact) derive from the helped line: copied from the rebuilt compact, as a re-record stores them
            built = json.loads(hs.build(key, new_compact, prompt)[0])['rubric']['impact']
            data = json.loads(new)
            part = data['rubric'].setdefault('impact', {})
            for field in ('reach', 'reach' + claim_check.SC.SOURCE_SUFFIX, 'reach_fact'):
                if field in built:
                    part[field] = built[field]
                else:
                    part.pop(field, None)
            print(f"{name}: reach as code derives it from the fixed helped line: {part.get('reach')}")
            new = json.dumps(data, ensure_ascii=False)
        if adds:   # the stored answer's summary gets the sentence (the compact's support line is kept out of the stored answer by build)
            data = json.loads(new)
            for spec in adds:
                summary, sentence = [x.strip() for x in str(spec).split('::')][:2]
                part, field = claim_check.ANSWER_SUMMARIES[{'audit': 'audit', 'impact': 'impact', 'qol': 'qualityOfLife'}[summary]]
                data[part][field] = (data[part][field].rstrip() + ' ' + sentence).strip()
                print(f'{name}: added to the {summary} summary: {sentence[:100]}')
            new = json.dumps(data, ensure_ascii=False)
        if chips:   # the stored answer takes the chips the rebuilt compact derives (padded with none)
            built = json.loads(hs.build(key, new_compact, prompt)[0])['rubric']['impact']
            data = json.loads(new)
            data['rubric'].setdefault('impact', {})['chips'] = built.get('chips')
            print(f"{name}: chips set to {built.get('chips')}")
            new = json.dumps(data, ensure_ascii=False)
        touched = []   # 2026-10-31 (the owner: medals matter as much as summaries): a medal a reviewer set (level or counted fact) takes its level, source, fact and figure from the rebuilt compact, so the stored figure never disagrees with the level
        for setting in settings:
            target = setting.partition('=')[0].strip()
            if target.startswith('impact.'):
                question = target[len('impact.'):]
                question = question[:-5] if question.endswith('_fact') else question
                if question in {k for k, *_ in impact_call.questions()} and question not in touched:
                    touched.append(question)
        if touched:   # 2026-10-31 (the owner: "reviewers should make sure that medals have citations"): a medal set to a level cites an item of the evidence
            held_items = claim_check.evidence_items(prompt)
            for medal in touched:
                now = _token_now(new_compact, 'medals', [medal])
                if now and now[0] != 'none_found' and not (now[1] and now[1].isdigit() and int(now[1]) in held_items):
                    raise SystemExit(f"{name}: medal {medal}={now[0]} cites no item of the evidence ({'@' + now[1] if now[1] else 'no @N'}): set it with "
                                     f"--set impact.{medal}={now[0]}@ITEM from the item that shows it, or remove it with --set impact.{medal}=none_found. Nothing saved.")
        if touched and not helped:
            import medal_numbers as mn
            built = json.loads(hs.build(key, new_compact, prompt)[0])['rubric']['impact']
            data = json.loads(new)
            part = data['rubric'].setdefault('impact', {})
            for medal in touched:
                for field in (medal, medal + claim_check.SC.SOURCE_SUFFIX, medal + '_fact', mn.field(medal)):
                    if field in built:
                        part[field] = built[field]
                print(f"{name}: {medal} as the fixed compact builds it: {part.get(medal)}" + (f" ({part.get(mn.field(medal))})" if part.get(mn.field(medal)) is not None else ''))
            new = json.dumps(data, ensure_ascii=False)
        removed_medals = [s.partition('=')[0].strip()[len('impact.'):] for s in settings
                          if s.startswith('impact.') and s.partition('=')[2].strip().partition('@')[0] == 'none_found']
        if removed_medals:   # the level code derives from the fixed compact (Reach from helped:), as a re-record would store it
            built = json.loads(hs.build(key, new_compact, prompt)[0])['rubric']['impact']
            data = json.loads(new)
            part = data['rubric'].setdefault('impact', {})
            for medal in removed_medals:
                for field in (medal, medal + claim_check.SC.SOURCE_SUFFIX, medal + '_fact'):
                    if field in built:
                        part[field] = built[field]
                    else:
                        part.pop(field, None)
                print(f"{name}: {medal} as code derives it from the fixed compact: {part.get(medal)}")
            new = json.dumps(data, ensure_ascii=False)
    elif str(local_id).startswith('hand-'):
        print(f'{name}: no tracked compact for this held answer ({local_id}): fixed in the stored answer only; a later '
              're-record must start from the stored answer, not an older compact.')
    if cut and not tracked:   # 2026-10-31 (the owner): a hand answer's fix drops what cannot be verified; a model never writes its summary again (it added unverified sentences)
        new = run.rewrite_cut_summaries(local_id, key, name, prompt, new, cut)
    if str(local_id).startswith('hand-') and 'other' == (
            (json.loads(new).get('rubric', {}).get('impact') or {}).get('organisation_type') or 'other'):
        # The new types follow-up (2026-10-22): no hand answer is stored as type `other` (9.100.0, the owner: "we should
        # never 'other' an employer"): a fix that sets, unsets or keeps `other` is refused; set the type that covers its main
        # line of work (`--set impact.organisation_type=TYPE@N`), or report the employer for a new type.
        raise SystemExit(f'{name}: a hand answer is never stored as type `other` (9.100.0): set its type with '
                         '`--set impact.organisation_type=TYPE@N` (howToGradeEvidenceBased 4.1), or report it for a new type. Nothing saved.')
    with run.db:
        run.db.execute('UPDATE ai_batch_items SET answer = ? WHERE local_id = ? AND task = ? AND key = ? AND applied_at_ms = ?', (new, local_id, task, key, HELD))
        if widened:
            run.db.execute('UPDATE ai_batch_items SET prompt = ? WHERE local_id = ? AND task = ? AND key = ? AND applied_at_ms = ?', (prompt, local_id, task, key, HELD))
            print(f'{name}: its stored evidence now holds the work file\'s newer items it cites (own searches since it was recorded).')
    if new_compact is not None:
        import hand_score as hs
        with open(hs.TRACKED, 'a') as f:
            f.write(json.dumps({**tracked, 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
                                'compact': new_compact, 'fixed': True}, ensure_ascii=False) + '\n')
        print(f'{name}: the fix is written into its tracked compact too ({local_id}).')
    data = json.loads(new)
    sentences = sum(1 for claim in removed if claim['kind'] == 'summary')
    print(f"{name}: dropped {sentences} sentence(s), unset {len(removed) - sentences} answer(s), wrote again: {', '.join(cut) or 'none'}; still held. "
          f"Spent ${sum(run.spent.values()):.3f}.")
    for score, (part, field) in claim_check.ANSWER_SUMMARIES.items():
        print(f"\n{claim_check.SUMMARY_TITLES[score]} ({scorecard.word_count(data[part][field])} words): {data[part][field]}")


def discard(keys, note='', session=None):
    """Drops held answers: the server never sees them; the employer can be asked again (it counts as a failed try)."""
    run = Run(large=False)
    rows = held_rows(run.db, set(keys))
    _gate(session, 'discard', [(row[0], row[2]) for row in rows])   # 2026-10-26: the role (evidence_gateway.authorise)
    discard_rows(run.db, keys, rows, note, session=session)


def discard_rows(db, keys, rows, note, session=None, record=True):
    """The discard itself, on a connection (2026-10-27, safeguards J: rollback.py discards a run's held answers with it too).
    ROWS are held_rows' rows (local_id, task, key, ...). Each discarded answer is a run action (run_log.py)."""
    # A review row still held with no answer behind it (2026-10-18: "tti" and "schneider", whose answers went when the keys
    # were split): closed with the note, as nothing else can see it.
    orphans = db.execute(f"""SELECT r.local_id, r.task, r.key FROM ai_batch_review r WHERE r.status = 'held'
                                AND r.key IN ({','.join('?' * len(keys))}) AND NOT EXISTS (SELECT 1 FROM ai_batch_items i
                                WHERE i.local_id = r.local_id AND i.task = r.task AND i.key = r.key)""", list(keys)).fetchall()
    lid = _only_local_id()
    if orphans and lid is not None:
        orphans = [o for o in orphans if o[0] == lid]
    if orphans:
        with db:
            for local_id, task, key in orphans:
                db.execute("UPDATE ai_batch_review SET status = 'discarded', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = ? AND key = ?",
                           (now_ms(), f'orphan (no answer behind it): {note}', local_id, task, key))
        print(f'Closed {len(orphans)} orphan review row(s) with no answer behind them.')
    with db:
        for local_id, task, key, *_ in rows:
            db.execute('UPDATE ai_batch_items SET answer = NULL, applied_at_ms = NULL, error = ? WHERE local_id = ? AND task = ? AND key = ?',
                       (json.dumps({'note': f'discarded in review: {note}'})[:2000], local_id, task, key))
            db.execute("UPDATE ai_batch_review SET status = 'discarded', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = ? AND key = ?",
                       (now_ms(), note, local_id, task, key))
    if record:   # 2026-10-27 (safeguards J): each discarded answer, under the session's run tag (rollback.py undoes with record=False)
        import run_log
        for local_id, task, key, *_ in rows:
            run_log.record('discard', session=session, key=key, local_id=local_id, outcome='discarded')
    print(f'Discarded {len(rows)} answer(s).')


def reopen(keys, note='', session=None):
    """Puts an employer's live answer back under review when a review standard has changed: held again, while the published
    answer stays live until a new one is released. Then `reask --note`, `fix` or `release` it like any held answer.
    2026-10-26 (the coordinator): the target is the employer's current live answer whatever wrote it, a hand answer published
    at add included. Its own released review is reopened; a reapply copy takes the released review's context; an answer with
    no review of its own gets a held review that says it was published without one."""
    if not note.strip():
        raise SystemExit('Say why it is reopened: --note "..."')
    _gate(session, 'reopen', [('', key) for key in keys])   # 2026-10-26: the role (evidence_gateway.authorise)
    run = Run(large=False)
    reopened = []
    with run.db:
        for key in keys:
            live = published_answers(run.db).get(key)
            if not live:
                print(f'{key}: no live answer to reopen')
                continue
            local_id, name = live[0], live[1]
            own = run.db.execute("SELECT status, note FROM ai_batch_review WHERE local_id = ? AND task = 'company-ai' AND key = ? "
                                 "ORDER BY reviewed_at_ms DESC LIMIT 1", (local_id, key)).fetchone()
            if own and own[0] == 'held':
                print(f'{key}: its live answer {local_id} is already held for review; nothing reopened')
                continue
            if own and own[0] == 'released':
                run.db.execute("UPDATE ai_batch_review SET status = 'held', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = 'company-ai' AND key = ?",
                               (now_ms(), f'Reopened: {note.strip()} (released before: {own[1] or ""})', local_id, key))
            else:
                released = run.db.execute("""SELECT local_id, note FROM ai_batch_review WHERE key = ? AND task = 'company-ai' AND status = 'released'
                                             ORDER BY reviewed_at_ms DESC LIMIT 1""", (key,)).fetchone()
                if released and local_id.startswith(REAPPLY_PREFIX) and not local_id.startswith(REVIEWED_REAPPLY_PREFIX):
                    # A reapply (code rules on the released answer, no model) carries the reviewed levels: its copy of the
                    # released review's context is what's reopened (2026-10-06, the legal-window corrections).
                    run.db.execute("""INSERT INTO ai_batch_review (local_id, task, key, employer_name, held_at_ms, size_json, second_opinion,
                                          disagreements_json, claims_json, cost, status, matters_json)
                                      SELECT ?, task, key, employer_name, ?, size_json, second_opinion, disagreements_json, claims_json, 0, 'held',
                                          matters_json FROM ai_batch_review WHERE local_id = ? AND task = 'company-ai' AND key = ?""",
                                   (local_id, now_ms(), released[0], key))
                    run.db.execute("UPDATE ai_batch_review SET reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = 'company-ai' AND key = ?",
                                   (now_ms(), f'Reopened: {note.strip()} (released before: {released[1] or ""})', local_id, key))
                else:
                    run.db.execute("""INSERT INTO ai_batch_review (local_id, task, key, employer_name, held_at_ms, cost, status, reviewed_at_ms, note)
                                      VALUES (?, 'company-ai', ?, ?, ?, 0, 'held', ?, ?)""",
                                   (local_id, key, name, now_ms(), now_ms(),
                                    f'Reopened: {note.strip()}' + (f' (released before: {released[1] or ""}; its live answer {local_id} replaced it)' if released else ' (published without a review)')))
            # Held again, so a `release` after drops publishes the changed answer; the server has applied this one already.
            run.db.execute("UPDATE ai_batch_items SET applied_at_ms = ? WHERE local_id = ? AND task = 'company-ai' AND key = ?", (HELD, local_id, key))
            reopened.append(name)
            import run_log   # 2026-10-27 (safeguards J)
            run_log.record('reopen', session=session, key=key, local_id=local_id, outcome='held')
    print(f"Reopened {len(reopened)} answer(s): {', '.join(reopened) or 'none'}. Published answers stay live until new ones are released.")


def recheck_summaries(keys=(), every=False, max_spend=5.0, dry_run=False):
    """Checks the cited summary sentences of answers published before every answer's were (2026-10-02), in a Batch API job
    of the cheap model, and publishes again, without them, those with sentences their evidence doesn't back. Large
    employers' answers are left to the review (their every cited claim was checked)."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    latest = {}
    for key, name, version, prompt, answer in run.db.execute(
            "SELECT key, employer_name, prompt_version, prompt, answer FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0 "
            'AND apply_error IS NULL AND answer IS NOT NULL ORDER BY answered_at_ms'):
        latest[key] = (name, version, prompt, answer)
    reviewed = {key for (key,) in run.db.execute('SELECT DISTINCT key FROM ai_batch_review')}
    chosen = {key: row for key, row in latest.items() if key not in reviewed and (every or key in keys)}
    _, _, lines = run.check_requests([(key, name, prompt, answer) for key, (name, _, prompt, answer) in chosen.items()],
                                     SUMMARY_CHECK_MODEL, lambda claim: claim.get('mode') in ('summary', 'rule'), missing_fails=True)
    estimate = len(lines) * SUMMARY_CHECK_COST
    print(f'{len(chosen)} published answer(s) (large employers left to the review); {len(lines)} summary sentence(s) not checked before: '
          f'about ${estimate:.2f}.')
    if dry_run:
        print('Dry run: nothing sent.')
        return
    if estimate > max_spend:
        raise SystemExit(f'That passes --max-spend ${max_spend:.2f}: nothing sent.')
    local_id = f"{RECHECK_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, NULL, 'company-ai', 'recheck', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, len(chosen), now_ms()))
        run.db.executemany(f"""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, {CHECKING})""",
                           [(local_id, key, name, version, prompt, answer, now_ms()) for key, (name, version, prompt, answer) in chosen.items()])
    run.send_summary_checks(local_id, set(chosen))
    run.finish_checks()
    print(f"Spent about ${sum(run.spent.values()):.2f}.")
    health_report(run, 'recheck')


REWRITE_COST = 0.025   # a summary written again, live (the whole evidence of ~25k tokens to 3.8 Flash), and its new sentences checked


def cut_in_log(answer_text, removed):
    """claim_check.cut_too_far for a published answer, whose removed sentences are known only from claim_checks/dropped.jsonl."""
    answer, out = json.loads(answer_text), {}
    for score, (part, field) in claim_check.ANSWER_SUMMARIES.items():
        gone = [claim for claim in removed if claim['score'] == score]
        text = (answer.get(part) or {}).get(field, '')
        left = 0 if text in claim_check.EMPTIED_SUMMARIES.values() else len(claim_check.sentences(text))
        if gone and (2 * len(gone) >= left + len(gone) or scorecard.word_count(text) < claim_check.REWRITE_UNDER_WORDS):
            out[score] = (None, text, gone)
    return out


def rewrite_summaries(keys=(), every=False, max_spend=5.0, dry_run=False):
    """Writes again the published summaries a summary check cut too far before that was done automatically (2026-10-02, the
    user's ask: State of Illinois's Org Health summary went from 117 words to 39), checks their new sentences, and publishes
    the answers again."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer with a summary cut too far.')
    run = Run(large=False)
    latest = {}
    for local_id, key, name, version, prompt, answer in run.db.execute(
            "SELECT local_id, key, employer_name, prompt_version, prompt, answer FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0 "
            'AND apply_error IS NULL AND answer IS NOT NULL ORDER BY answered_at_ms'):
        latest[key] = (local_id, name, version, prompt, answer)
    removed = {}
    log = claim_check.OUT / 'dropped.jsonl'
    for row in map(json.loads, log.read_text().splitlines() if log.exists() else []):
        if row.get('stage') == 'summary check':
            removed.setdefault((row['local_id'], row['key']), []).append(
                {'kind': 'summary', 'score': row['where'].removesuffix(' summary'), 'claim': row['claim'], 'verdict': row.get('verdict')})
    chosen = {}
    for key, (local_id, name, version, prompt, answer) in latest.items():
        if (every or key in keys) and (local_id, key) in removed:
            cut = cut_in_log(answer, removed[(local_id, key)])
            if cut and run.has_jobs(key):
                chosen[key] = (name, version, prompt, answer, cut)
    summaries = sum(len(row[4]) for row in chosen.values())
    estimate = summaries * REWRITE_COST
    print(f'{len(chosen)} published answer(s) with {summaries} summary(ies) cut too far by the check: about ${estimate:.2f} to write them again.')
    for key, (name, *_, cut) in list(chosen.items())[:15]:
        print(f"  {name}: " + ', '.join(f"{score} ({scorecard.word_count(after)} words left, {len(gone)} sentence(s) removed)" for score, (_, after, gone) in cut.items()))
    if dry_run:
        print('Dry run: nothing sent.')
        return
    if estimate > max_spend:
        raise SystemExit(f'That passes --max-spend ${max_spend:.2f}: nothing sent.')
    local_id = f"{REWRITE_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        futures = {key: pool.submit(run.rewrite_cut_summaries, local_id, key, name, prompt, answer, cut)
                   for key, (name, _, prompt, answer, cut) in chosen.items()}
    rewritten = {key: future.result() for key, future in futures.items()}
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, NULL, 'company-ai', ?, ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, SUMMARY_REWRITE_MODEL, len(chosen), now_ms()))
        run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?)""",
                           [(local_id, key, name, version, prompt, rewritten[key], now_ms()) for key, (name, version, prompt, *_rest) in chosen.items()])
    print(f"Published again: {len(chosen)} answer(s), {run.stats['summaries rewritten']} summary(ies) written again; spent about ${sum(run.spent.values()):.2f}.")


def recheck_rewrites(max_spend=1.0, dry_run=False):
    """Runs the denial check (claim_check.denials) over published summaries written again before it existed (2026-10-02):
    a new sentence citing nothing that denies one of its answer's own findings ("no enforcement actions" beside a minor
    fine) is dropped, and the answer published again."""
    run = Run(large=False)
    latest = {}
    for local_id, key, name, version, prompt, answer in run.db.execute(
            "SELECT local_id, key, employer_name, prompt_version, prompt, answer FROM ai_batch_items WHERE task = 'company-ai' "
            'AND applied_at_ms > 0 AND apply_error IS NULL AND answer IS NOT NULL ORDER BY answered_at_ms'):
        latest[key] = (local_id, name, version, prompt, answer)
    log = claim_check.OUT / 'rewrites.jsonl'
    rows = [row for row in map(json.loads, log.read_text().splitlines() if log.exists() else [])
            if row.get('kept') == 'rewrite' and 'denied' not in row and latest.get(row['key'], (None,))[0] == row['local_id']]
    print(f'{len(rows)} published rewritten summaries not checked for denials: about ${len(rows) * 0.0006:.2f}.')
    if dry_run or len(rows) * 0.0006 > max_spend:
        print('Dry run: nothing sent.' if dry_run else f'That passes --max-spend ${max_spend:.2f}: nothing sent.')
        return
    changed = {}

    def one(row):
        local_id, name, version, prompt, answer = latest[row['key']]
        uncited = [s for s in claim_check.sentences(row['rewritten']) if s not in claim_check.sentences(row['cut']) and not claim_check.CITATION.search(s)]
        denied, cost = claim_check.denials(run.client, uncited, claim_check.findings(answer, prompt))
        return row, denied, cost

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for row, denied, cost in pool.map(one, rows):
            run.spent['summary checks'] += cost
            if not denied:
                continue
            key = row['key']
            data = json.loads(changed.get(key) or latest[key][4])
            part, field = claim_check.ANSWER_SUMMARIES[row['score']]
            text = data.get(part, {}).get(field, '')
            for sentence in denied:
                text = ' '.join(text.replace(sentence, '').split())
            data.setdefault(part, {})[field] = text
            changed[key] = json.dumps(data, ensure_ascii=False)
            print(f"  {latest[key][1]} ({row['score']}): dropped {denied}")
    if changed:
        local_id = f"{REWRITE_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        with run.db:
            run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                              VALUES (?, NULL, 'company-ai', ?, ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, claim_check.MODEL, len(changed), now_ms()))
            run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms)
                                  VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?)""",
                               [(local_id, key, latest[key][1], latest[key][2], latest[key][3], answer, now_ms()) for key, answer in changed.items()])
    print(f"Published again: {len(changed)} answer(s); spent about ${sum(run.spent.values()):.3f}.")


PAY_RULE_PREFIX = 'jsfg-company-ai-payrule-'   # copies of published answers with the pay rule applied


def apply_pay_rule_published(keys=(), every=False, max_spend=1.0, dry_run=False):
    """The pay rule (python/pay_level.py) on answers published before it (2026-10-02): a clear measure goes into the prompt
    as its pay item and sets compensation; otherwise a cited level that differs from our estimate's is double checked and
    becomes `unknown` when its source doesn't compare pay with the market. Changed answers are published again. Employers
    that were reviewed (large ones) are left to their next answer."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    latest = {}
    for local_id, key, name, version, prompt, answer in run.db.execute(
            "SELECT local_id, key, employer_name, prompt_version, prompt, answer FROM ai_batch_items WHERE task = 'company-ai' "
            'AND applied_at_ms > 0 AND apply_error IS NULL AND answer IS NOT NULL ORDER BY answered_at_ms'):
        latest[key] = (local_id, name, version, prompt, answer)
    reviewed = {key for (key,) in run.db.execute('SELECT DISTINCT key FROM ai_batch_review')}
    chosen = {key: row for key, row in latest.items() if key not in reviewed and (every or key in keys) and run.has_jobs(key)}
    run.pay.update(pay_level.measure({key: row[1] for key, row in chosen.items()}))
    plan = {}
    for key, (local_id, name, version, prompt, answer) in chosen.items():
        new_prompt = prompt if pay_level.pay_item(prompt)[0] else pay_level.add_evidence(prompt, run.pay.get(key))[0]
        plan[key] = (name, version, new_prompt, answer, pay_level.apply(answer, new_prompt, run.pay.get(key))[1])
    counts = Counter(what for *_, what in plan.values())
    print(f'{len(chosen)} published answer(s) (reviewed ones aside): ' + ', '.join(f'{n} {what}' for what, n in counts.most_common()))
    if dry_run or (counts['check'] + counts['check higher']) * 0.0004 > max_spend:
        print('Dry run: nothing sent.' if dry_run else f'That passes --max-spend ${max_spend:.2f}: nothing sent.')
        return
    local_id = f"{PAY_RULE_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    todo = {key: row for key, row in plan.items() if row[4] in ('set', 'check', 'check higher')}
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, NULL, 'company-ai', 'pay-rule', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, len(todo), now_ms()))
        run.db.executemany(f"""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                               VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, {CHECKING})""",
                           [(local_id, key, name, version, prompt, answer, now_ms()) for key, (name, version, prompt, answer, _) in todo.items()])
    rows = run.apply_pay_rule(local_id, [(key, row[3], None) for key, row in todo.items()])
    changed = 0
    with run.db:
        for key, text, _ in rows:
            if text != todo[key][3]:
                run.db.execute(f'UPDATE ai_batch_items SET answer = ?, answered_at_ms = ?, applied_at_ms = NULL WHERE local_id = ? AND key = ? AND applied_at_ms = {CHECKING}',
                               (text, now_ms(), local_id, key))
                changed += 1
            else:
                run.db.execute('DELETE FROM ai_batch_items WHERE local_id = ? AND key = ?', (local_id, key))
    print(f"Published again: {changed} answer(s) with their compensation changed; spent about ${sum(run.spent.values()):.3f}.")


REAPPLY_PREFIX = 'jsfg-company-ai-reapply-'   # published answers handed to the server again, for its current scoring


AREA_PREFIX = 'jsfg-company-ai-area-'   # published answers whose Area of Impact a reviewer set (the owner's 8.29.0 rule)


def set_area_published(path, dry_run=False):
    """The owner's Area of Impact rule (8.29.0: any defence, military or police work, any crypto or gambling tie, or other
    money from hurting people takes every Area of Impact point) on published answers. Each line of `path` is
    key<TAB>level<TAB>evidence item<TAB>why, read by hand (experiments/2026-10-05_harmful_ties_published.ipynb); level is
    harmful_ties, or harmful_industry for a core harmful business. The answer is published again with that level and its
    source (no model cost). Run only once the server knows the level (its restart after 8.29.0)."""
    rows = [line.split('\t') for line in Path(path).read_text().splitlines() if line.strip() and not line.startswith('#')]
    run = Run(large=False)
    latest = published_answers(run.db)
    plan, skipped = {}, []
    for row in rows:
        key, level, item, why = (part.strip() for part in (row + ['', '', ''])[:4])
        key = key.lower()
        if level not in ('harmful_ties', 'harmful_industry') or not item.isdigit():
            raise SystemExit(f'{path}: "{key}" needs harmful_ties or harmful_industry and an item number.')
        if key not in latest:
            skipped.append(f'{key} (no published answer)')
            continue
        local_id, name, version, prompt, answer = latest[key]
        if int(item) not in claim_check.evidence_items(prompt):
            skipped.append(f'{key} (no item [{item}] in its evidence)')
            continue
        parsed = json.loads(answer)
        impact = parsed.setdefault('rubric', {}).setdefault('impact', {})
        before = impact.get('impact_area')
        if before == level:
            skipped.append(f'{key} (already {level})')
            continue
        impact['impact_area'], impact[f'impact_area{claim_check.SC.SOURCE_SUFFIX}'] = level, int(item)
        plan[key] = (name, version, prompt, json.dumps(parsed, ensure_ascii=False), before, why)
    print(f'{len(plan)} published answer(s) to set: ' + ', '.join(f'{plan[k][0]} {plan[k][4]} -> {level}' for k in sorted(plan)
                                                                   for level in [json.loads(plan[k][3])['rubric']['impact']['impact_area']]))
    if skipped:
        print('Left as they are: ' + '; '.join(skipped))
    if dry_run or not plan:
        print('Dry run: nothing sent.' if dry_run else 'Nothing to send.')
        return
    local_id = f"{AREA_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, NULL, 'company-ai', 'area-rule', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, len(plan), now_ms()))
        run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?)""",
                           [(local_id, key, name, version, prompt, answer, now_ms()) for key, (name, version, prompt, answer, _, _) in plan.items()])
    claim_check.OUT.mkdir(exist_ok=True)
    with (claim_check.OUT / 'area_rule.jsonl').open('a') as handle:
        handle.writelines(json.dumps({'key': key, 'local_id': local_id, 'from': before, 'why': why,
                                      'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}) + '\n'
                          for key, (_, _, _, _, before, why) in plan.items())
    print(f'Published again: {len(plan)} answer(s) under {local_id}.')


def newer_than_published(db, published):
    """Keys whose newest answer is newer than the published one and not applied yet: released or collected, waiting for the
    server (not held, which has applied_at_ms HELD, nor refused, which has an apply_error)."""
    rows = db.execute("SELECT key, local_id, answered_at_ms, applied_at_ms, apply_error, answer IS NOT NULL FROM ai_batch_items "
                      "WHERE task = 'company-ai'").fetchall()
    published_at = {key: answered for key, local_id, answered, *_ in rows if key in published and published[key][0] == local_id}
    return {key for key, _, answered, applied, error, has_answer in rows
            if key in published and applied is None and error is None and has_answer and answered > published_at.get(key, 0)}


def published_answers(db):
    """{key: (local_id, name, prompt version, prompt, answer)}: each employer's latest answer the server applied."""
    latest = {}
    for local_id, key, name, version, prompt, answer in db.execute(
            "SELECT local_id, key, employer_name, prompt_version, prompt, answer FROM ai_batch_items WHERE task = 'company-ai' "
            'AND applied_at_ms > 0 AND apply_error IS NULL AND answer IS NOT NULL ORDER BY answered_at_ms'):
        latest[key] = (local_id, name, version, prompt, answer)
    return latest


def gate_published(keys=(), every=False, max_spend=5.0, dry_run=False):
    """The negative-findings gate for answers published before it (2026-10-03): standard employers whose latest published
    answer has a finding against them are asked again with today's prompt (send --from-published), so the new answer goes
    through the gate (python/negative_gate.py) like any other. Large and reviewed employers are left out: their answers were
    read against their sources. Their published answers stay live until the new ones are applied."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    reviewed = {key for (key,) in run.db.execute('SELECT DISTINCT key FROM ai_batch_review')}
    chosen = {key: row for key, row in published_answers(run.db).items() if (every or key in keys) and key not in reviewed}
    roles = run.open_roles(list(chosen))
    plan, kinds = [], Counter()
    for key, (_, name, _, prompt, answer) in sorted(chosen.items()):
        if roles.get(key, 0) >= LARGE_OPEN_ROLES:
            continue
        try:
            found = negative_gate.findings(answer, prompt, name)
        except (TypeError, ValueError, KeyError):
            continue
        if found['negative']:
            plan.append(key)
            kinds.update(item.split(':')[0] for item in found['negative'])
    estimate = len(plan) * (COST_STANDARD + 0.02)
    print(f'{len(plan)} of {len(chosen)} published standard employer(s) have a finding against them: asked again with today\'s prompt and '
          f'gated, about ${estimate:.2f}. Most common: ' + ', '.join(f'{k} {n}' for k, n in kinds.most_common(6)))
    if dry_run or not plan:
        print('Dry run: nothing sent.' if dry_run else 'Nothing to send.')
        return plan
    send(keys=plan, max_spend=max_spend, batch_size=max(len(plan), 1), from_published=True)
    return plan


def reapplied(key, name, prompt, answer):
    """(prompt with our own data's items, the answer under today's rules needing no model, [what changed, one line each],
    {'owned', 'raised', 'ruled', 'renamed'}): our own data and filings (own_data.py), the completeness rules
    (completeness.py), the claim rules needing no model on its answers and list items (claim_check.rule_checks: a review
    theme no summary or second review states) and sources named as they are (claim_check.named_sources). Summary sentences
    stay as published but for the source they name. On an error the answer comes back as it was."""
    try:
        measured = own_data.measure({key: (name, prompt)}).get(key)
        with_items, _ = own_data.add_evidence(prompt, measured)
        text, owned = own_data.apply(answer, with_items)
        text, raised = completeness.apply(text, with_items, claim_check.own_site(with_items)[0] or name)
        # The rules needing no model (claim_check.rule_checks) on its answers and list items, as a new answer gets them:
        # one published before a rule existed fails it here (a theme no summary or second review states).
        ruled = [claim for claim in claim_check.rule_failures(text, with_items) if claim['kind'] == 'answer']
        text = claim_check.drop_claims(text, ruled) if ruled else text
        text, renamed = claim_check.named_sources(text, with_items, name)
        # Summary sentences stay as published but for one rule (8.40.0): a qualified denial of a grave accusation nothing
        # raised ("no systemic fraud") goes, unless that cuts its summary too far (left for a rewrite, listed).
        denials = [claim for claim in claim_check.rule_failures(text, with_items)
                   if claim['kind'] == 'summary' and (claim.get('verdict') or {}).get('reason') == claim_check.QUALIFIED_DENIAL_REASON]
        kept_denials = []
        if denials:
            dropped = claim_check.drop_claims(text, denials)
            too_far = claim_check.cut_too_far(text, dropped, denials)
            kept_denials = [claim for claim in denials if claim['score'] in too_far]
            denials = [claim for claim in denials if claim['score'] not in too_far]
            text = claim_check.drop_claims(text, denials) if denials else text
    except Exception as error:  # noqa: BLE001 - that employer goes back as it was
        print(f'  {name}: own data and completeness skipped ({str(error)[:100]})')
        return prompt, answer, [], {'owned': [], 'raised': [], 'ruled': [], 'renamed': [], 'denials': [], 'kept_denials': []}
    changed = owned + [f"{c['question']} {c.get('from') or 'none'} -> {c['to']} ({c['kind']}, [{c['n']}])" for c in raised]
    changed += [f"{c['key']} dropped (rule: {c['verdict']['reason'][:60]})" for c in ruled]
    changed += [f'source named: "{old[:50]}" -> "{new[:50]}"' for old, new in renamed]
    changed += [f'qualified denial dropped: "{claim["claim"][:70]}"' for claim in denials]
    return with_items, text, changed, {'owned': owned, 'raised': raised, 'ruled': ruled, 'renamed': renamed, 'denials': denials,
                                       'kept_denials': kept_denials}


def reapply_published(keys=(), every=False, dry_run=False):
    """Scorecard v6 on answers already published (2026-10-03), at no model cost: each employer's latest applied answer is
    handed to the server again, which gates it with v6's evidence rules (review pages and their counts, the employer's own
    site, registers, whether it's an agency) and scores it. Standard employers' answers also get our own data and filings
    (python/own_data.py), the completeness rules (python/completeness.py) and the claim rules needing no model on their
    answers and list items (claim_check.rule_checks: a review theme no summary or second review states, 2026-10-04); a large
    or reviewed employer's are only listed
    here (CLAUDE.md: its answers are read before they change), and its answer goes back as it was. Run it after the server
    has restarted on the v6 scorecard: a server still on v5 would score the copies the old way."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    started = now_ms()
    reviewed = {key for (key,) in run.db.execute('SELECT DISTINCT key FROM ai_batch_review')}
    chosen = {key: row for key, row in published_answers(run.db).items() if (every or key in keys) and run.has_jobs(key)}
    # An answer released but not yet applied is newer than the published one: handing the published one back would undo it
    # (2026-10-06: a reapply begun as 41 reviewed answers were released handed back their old versions). Those wait for the
    # next reapply.
    waiting = newer_than_published(run.db, chosen)
    if waiting:
        print(f'{len(waiting)} employer(s) left out: a newer answer waits for the server ({", ".join(sorted(waiting)[:5])}...).')
        chosen = {key: row for key, row in chosen.items() if key not in waiting}
    roles = run.open_roles(list(chosen))
    large = {key for key in chosen if key in reviewed or roles.get(key, 0) >= LARGE_OPEN_ROLES}
    plan, listed, counts = [], [], Counter()
    for key, (local_id, name, version, prompt, answer) in sorted(chosen.items()):
        new_prompt, new_answer = prompt, answer
        with_items, text, changed, _ = reapplied(key, name, prompt, answer)
        if changed and key in large:
            listed.append((name, key, changed))
            counts['large: listed for review'] += 1
        elif changed:
            new_prompt, new_answer = with_items, text
            counts['standard: changed'] += 1
        counts['handed back'] += 1
        plan.append((key, name, version, new_prompt, new_answer))
    print(f"{len(chosen)} published answer(s): " + ', '.join(f'{n} {what}' for what, n in counts.most_common()))
    for name, key, changed in listed:
        print(f'  large, for review: {name} (`{key}`): ' + '; '.join(changed))
    if dry_run:
        print('Dry run: nothing handed to the server.')
        return
    # A release (or any new answer) during the run, which takes minutes, is newer than what was read: leave that one out.
    since = {key for (key,) in run.db.execute("SELECT DISTINCT key FROM ai_batch_items WHERE task = 'company-ai' AND answered_at_ms >= ?",
                                              (started,))}
    if since & {key for key, *_ in plan}:
        print(f'{len(since & {key for key, *_ in plan})} employer(s) left out: a newer answer arrived during the run.')
        plan = [row for row in plan if row[0] not in since]
    local_id = f"{REAPPLY_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, NULL, 'company-ai', 'reapply', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, len(plan), now_ms()))
        run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, NULL)""",
                           [(local_id, key, name, version, prompt, answer, now_ms()) for key, name, version, prompt, answer in plan])
    print(f'Handed {len(plan)} answer(s) back to the server as {local_id}; it applies them within a minute.')


REVIEWED_REAPPLY_PREFIX = 'jsfg-company-ai-reapply-reviewed-'


def with_published_levels(text, published, questions):
    """The answer with these scorecard questions (and their citations) as the published answer had them."""
    answer, before = json.loads(text), json.loads(published)
    for part, values in (answer.get('rubric') or {}).items():
        old = (before.get('rubric') or {}).get(part) or {}
        if not isinstance(values, dict):
            continue
        for question in questions:
            for field in (question, f'{question}{claim_check.SC.SOURCE_SUFFIX}'):
                if field in old:
                    values[field] = old[field]
                elif field in values and question in {q['key'] for q in claim_check.SC.RUBRIC.get(part, [])}:
                    del values[field]
    return json.dumps(answer, ensure_ascii=False)


def release_reapply(path, dry_run=False):
    """The large employers' answers under today's rules needing no model (`reapply` only lists them), after the hand read
    CLAUDE.md asks for. The file (experiments/2026-10-06_large_reapply_review.ipynb writes one) is JSON: [{"key", "note",
    "keep": [questions], "unrename": [sentence openings], "replace": [[old text, the reviewer's wording]]}]. Each employer's latest published answer goes through
    `reapplied` again; a question in `keep` (a raised finding its item didn't bear out) stays as published, and a sentence
    in `unrename` keeps the source it named. The answer then goes back to the server, with the note in ai_batch_review."""
    decisions = json.loads(Path(path).read_text())
    short = [d.get('key') for d in decisions if len(str(d.get('note') or '').strip()) < RELEASE_NOTE_MIN]
    if short:
        raise SystemExit(f'Say in each note what was checked against the sources (CLAUDE.md): {", ".join(map(str, short[:5]))}. Nothing released.')
    run = Run(large=False)
    published = published_answers(run.db)
    plan, counts = [], Counter()
    for decision in decisions:
        key = decision['key']
        if key not in published:
            counts['no published answer'] += 1
            continue
        _, name, version, prompt, answer = published[key]
        with_items, text, changed, parts = reapplied(key, name, prompt, answer)
        # Only the changes that were read: a rule adopted (or an answer published) since the read changes what this would
        # publish, so that employer waits for a new read.
        if 'changed' in decision and sorted(decision['changed']) != sorted(changed):
            counts['changed since the read: left for a new read'] += 1
            print(f'  {name}: its changes differ from those read ({len(changed)} now, {len(decision["changed"])} read): skipped')
            continue
        keep = list(decision.get('keep') or [])
        if keep:
            text = with_published_levels(text, answer, keep)
        undo = [(new, old) for old, new in parts['renamed'] if any(old.startswith(opening) for opening in decision.get('unrename') or [])]
        if undo:
            text = replace_sentences(text, undo)
        if decision.get('replace'):
            # The reviewer's wording (a qualified denial too short a summary can't lose): it must pass the rules itself.
            text = replace_sentences(text, [tuple(pair) for pair in decision['replace']])
            still = [claim['claim'][:80] for claim in claim_check.rule_failures(text, with_items)
                     if claim['kind'] == 'summary' and any(claim['claim'] == new for _, new in decision['replace'])]
            if still:
                raise SystemExit(f'{name}: a replacement fails the rules itself: {still}. Nothing released.')
        if text == answer:
            counts['nothing changes'] += 1
            continue
        counts['released'] += 1
        note = decision['note'] + (f" Kept as published: {', '.join(keep)}." if keep else '')
        plan.append((key, name, version, with_items, text, note))
        print(f'  {name}: {len(changed)} change(s)' + (f', {len(keep)} kept as published' if keep else '') + (f', {len(undo)} source(s) left as named' if undo else ''))
    print(', '.join(f'{n} {what}' for what, n in counts.most_common()))
    if dry_run or not plan:
        print('Dry run: nothing released.' if dry_run else 'Nothing to release.')
        return
    local_id = f"{REVIEWED_REAPPLY_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, ?, 'company-ai', 'reapply', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, local_id, len(plan), now_ms()))
        run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, NULL)""",
                           [(local_id, key, name, version, prompt, text, now_ms()) for key, name, version, prompt, text, _ in plan])
        run.db.executemany("""INSERT INTO ai_batch_review (local_id, task, key, employer_name, held_at_ms, status, reviewed_at_ms, note)
                              VALUES (?, 'company-ai', ?, ?, ?, 'released', ?, ?)""",
                           [(local_id, key, name, now_ms(), now_ms(), note) for key, name, _, _, _, note in plan])
    print(f'Released {len(plan)} answer(s) under the rules as reviewed, as {local_id}.')


QUOTES_PREFIX = 'jsfg-claim-quotes-'
CHECK_COST = 0.0003   # a claim check's cost at most (Batch API; experiments: $0.00017-0.00034)


def store_claim_quotes(run, keys):
    """The claim checker's quotes for these employers' published answers, from the verdicts cached (no model cost): the
    passage behind each medal, for the scorecard's citations drawer (claim_quotes.py)."""
    import claim_quotes
    if not keys:
        return
    cache = claim_check.load_cache()
    latest = published_answers(run.db)
    stored = 0
    with run.db:
        for key in keys:
            if key in latest:
                _, name, _, prompt, answer = latest[key]
                try:
                    found, _ = claim_quotes.quotes_for(name, answer, prompt, cache, THOROUGH_VERIFY_MODEL)
                except Exception as error:  # noqa: BLE001 - that employer's drawer shows matched passages
                    run.log(f'  {name}: quotes not stored ({str(error)[:80]})')
                    continue
                claim_quotes.store(run.db, key, found)
                stored += len(found)
    run.log(f'Checked quotes stored for the citations drawer: {stored}')


def claim_quotes_published(keys=(), every=False, check=False, max_spend=5.0, dry_run=False, resume_job=None):
    """The claim checker's quote behind every cited answer of published employers (claim_quotes.py), from the verdicts
    cached; with check, the claims never checked are checked first, in one Batch API job, and their quotes kept too."""
    import agent_budget
    import claim_quotes
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    chosen = {key: row for key, row in published_answers(run.db).items() if every or key in keys}
    cache, cache_path, model = claim_check.load_cache(), claim_check.OUT / 'verdicts.jsonl', THOROUGH_VERIFY_MODEL
    pending, found = {}, 0
    for key, (_, name, _, prompt, answer) in chosen.items():
        quotes, unchecked = claim_quotes.quotes_for(name, answer, prompt, cache, model)
        found += len(quotes)
        for cache_key, check_prompt, schema, claim in unchecked:
            pending.setdefault(cache_key, (check_prompt, schema, claim))
    estimate = len(pending) * CHECK_COST
    print(f'{len(chosen)} published answer(s): {found} checked quote(s) from cached verdicts; {len(pending)} cited claim(s) never checked '
          f'(about ${estimate:.2f} to check).')
    if dry_run:
        print('Dry run: nothing checked or stored.')
        return
    if check and pending:
        if resume_job:
            # A job sent before (its process ended while waiting): collect it rather than pay for a second one.
            # Named by its batches/... name, or by the display name its requests file carries.
            name = resume_job if resume_job.startswith('batches/') else run.find_job_name(resume_job)
            if not name:
                raise SystemExit(f'No batch job named {resume_job}.')
            job = run.client.batches.get(name=name)
            local_id = getattr(job, 'display_name', None) or name.split('/')[-1]
            print(f'Collecting {local_id} ({resume_job}).')
        else:
            if estimate > max_spend:
                raise SystemExit(f'About ${estimate:.2f}, over --max-spend ${max_spend:.2f}.')
            agent_budget.guard(estimate, f'claim checks for the quotes of {len(pending)} cited claim(s)')
            local_id = f"{QUOTES_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
            JOBS_DIR.mkdir(parents=True, exist_ok=True)
            source = JOBS_DIR / f'{local_id}.requests.jsonl'
            source.write_text(''.join(json.dumps({'key': cache_key, 'request': {
                'contents': [{'role': 'user', 'parts': [{'text': check_prompt}]}],
                'generationConfig': {'responseMimeType': 'application/json', 'responseSchema': schema, 'temperature': 0}}}, ensure_ascii=False) + '\n'
                for cache_key, (check_prompt, schema, _) in pending.items()), encoding='utf-8')
            from google.genai import types
            uploaded = run.client.files.upload(file=str(source), config=types.UploadFileConfig(display_name=local_id, mime_type='jsonl'))
            job = run.client.batches.create(model=model, src=uploaded.name, config={'display_name': local_id})
            print(f'Sent {local_id}: {len(pending)} claim check(s) as {job.name} (if this process ends first: --resume-job {job.name})')
        while state_name(job) not in TERMINAL:
            time.sleep(POLL_SECONDS)
            try:
                job = run.client.batches.get(name=job.name)
            except Exception as error:  # a dropped connection while it runs: ask again shortly
                if not transient(error) and 'timed out' not in str(error).lower():
                    raise
        if not (job.dest and job.dest.file_name):
            raise SystemExit(f'{local_id} ended {state_name(job)}: {getattr(job, "error", None)}')
        raw = run.client.files.download(file=job.dest.file_name)
        (JOBS_DIR / f'{local_id}.results.jsonl').write_bytes(raw)
        prices, checked = ea.PRICES.get(model) or {}, 0
        for line in raw.decode('utf-8').splitlines():
            if not line.strip():
                continue
            result = json.loads(line)
            cache_key, response = result.get('key'), result.get('response') or {}
            text = answer_text(response)
            if cache_key not in pending or not text:
                continue
            usage = response.get('usageMetadata') or {}
            cost = ((usage.get('promptTokenCount') or 0) * prices.get('input', 0) + (usage.get('candidatesTokenCount') or 0) * prices.get('output', 0)) / 1e6 / 2
            try:
                verdict = claim_check.settle_legal(pending[cache_key][2], {**json.loads(text, strict=False), 'cost': round(cost, 6)})
            except (TypeError, ValueError):
                continue
            claim_check.remember(cache, cache_path, cache_key, verdict)
            checked += 1
        print(f'{checked} claim(s) checked.')
    store_claim_quotes(run, list(chosen))


TIERS_PREFIX = 'jsfg-company-ai-tiers-'
TIERS_LOG = claim_check.OUT / 'tiers_published.jsonl'
TIER_CALL_COST = 0.007   # a tier call and its strengths search, per employer (experiments/2026-10-05_tier_call_benchmark)


def checked_tiers(answer, tier_text, prompt, name):
    """(the answer with the tiers its answers allow, after the checks a new answer gets without a model: an outside source
    for most tiers, our records lowering them; [what the merge changed]; [the changes that stand]). A change reads
    "leadership: steady -> exceptional [4]" (or "harm_reduced: major [5]"): it stands if its level does after the checks."""
    merged, changed = top_tiers.merge(answer, tier_text)
    if not changed:
        return answer, [], []
    text, _ = own_data.apply(merged, prompt)
    text, _ = completeness.apply(text, prompt, claim_check.own_site(prompt)[0] or name)
    ruled = [claim for claim in claim_check.rule_failures(text, prompt) if claim['kind'] == 'answer']
    text = claim_check.drop_claims(text, ruled) if ruled else text
    after = json.loads(text).get('rubric') or {}
    level_of = lambda change: change.rsplit(' [', 1)[0].split(' ')[-1]
    kept = [change for change in changed
            if (after.get(top_tiers.OWNER.get(change.split(':')[0], 'impact')) or {}).get(change.split(':')[0]) == level_of(change)]
    return text, changed, kept


def tiers_published(keys=(), every=False, max_spend=10.0, dry_run=False, resume=False):
    """The tier call (8.35.0) for answers published before it, so employers answered earlier can earn the top tiers too:
    each standard employer's latest published answer gets the strengths search added to its stored prompt and a tier call
    (one Batch API job for all), and the tiers its answers allow, after the rules needing no model (an outside source,
    our records), are handed back to the server. A large or reviewed employer's tiers are only listed (CLAUDE.md: its
    answers are read before they change). resume: collect the last such job sent (its searches are cached, so the prompts
    come back the same) instead of sending one."""
    import agent_budget
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    reviewed = {key for (key,) in run.db.execute('SELECT DISTINCT key FROM ai_batch_review')}
    chosen = {key: row for key, row in published_answers(run.db).items() if (every or key in keys) and run.has_jobs(key)}
    roles = run.open_roles(list(chosen))
    large = {key for key in chosen if key in reviewed or roles.get(key, 0) >= LARGE_OPEN_ROLES}
    estimate = len(chosen) * TIER_CALL_COST
    print(f'{len(chosen)} published answer(s) ({len(large)} large or reviewed: listed only); about ${estimate:.2f} in searches and tier calls.')
    if dry_run:
        print('Dry run: nothing searched or sent.')
        return
    if estimate > max_spend and not resume:
        raise SystemExit(f'About ${estimate:.2f}, over --max-spend ${max_spend:.2f}.')
    config = run.load_manifest()['tasks']['company-ai']
    search = config.get('searchFirst') or {}
    researcher = search_first.Researcher(RESEARCH_DIR, profile=search.get('profile'), provider=search.get('provider', 'parallel-fast'),
                                         one_request=search.get('oneRequest', False), public_records=PUBLIC_RECORD_SOURCES,
                                         evidence=search.get('evidence'))
    prompts, searched = {}, 0.0

    def one(key):
        _, name, _, prompt, _ = chosen[key]
        return key, *top_tiers.add_strengths(researcher, prompt, name, key)
    with concurrent.futures.ThreadPoolExecutor(max_workers=SEARCH_CONCURRENCY) as pool:
        for future in concurrent.futures.as_completed([pool.submit(one, key) for key in chosen]):
            try:
                key, prompt, _, cost = future.result()
            except Exception as error:  # noqa: BLE001 - that employer keeps its answer
                print(f'  search failed: {str(error)[:100]}')
                continue
            prompts[key] = prompt
            searched += cost
    researcher.save()
    asked = {key: prompt for key, prompt in prompts.items() if ROLE_BLOCK.search(prompt)}
    model = run.model_override or config['model']
    job = None
    if resume:
        sent = sorted((j for j in run.client.batches.list() if str(getattr(j, 'display_name', '') or '').startswith(TIERS_PREFIX)),
                      key=lambda j: j.display_name)
        job = sent[-1] if sent else None
        if job is None:
            raise SystemExit('No tier job to resume.')
        local_id = job.display_name
    else:
        agent_budget.guard(estimate, f'tier calls for {len(asked)} published answer(s)')
        local_id = f"{TIERS_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        source = JOBS_DIR / f'{local_id}.requests.jsonl'
        source.write_text(''.join(tier_line(key, config, prompt) + '\n' for key, prompt in asked.items()), encoding='utf-8')
        from google.genai import types
        uploaded = run.client.files.upload(file=str(source), config=types.UploadFileConfig(display_name=local_id, mime_type='jsonl'))
        job = run.client.batches.create(model=model, src=uploaded.name, config={'display_name': local_id})
        print(f'Sent {local_id}: {len(asked)} tier call(s) as {job.name}; new searches ${searched:.3f}')
    while state_name(job) not in TERMINAL:
        time.sleep(POLL_SECONDS)
        try:
            job = run.client.batches.get(name=job.name)
        except Exception as error:  # a dropped connection while it runs: ask again shortly
            if not transient(error) and 'timed out' not in str(error).lower():
                raise
    if not (job.dest and job.dest.file_name):
        raise SystemExit(f'{local_id} ended {state_name(job)}: {getattr(job, "error", None)}')
    raw = run.client.files.download(file=job.dest.file_name)
    (JOBS_DIR / f'{local_id}.results.jsonl').write_bytes(raw)
    tiers = {}
    for line in raw.decode('utf-8').splitlines():
        if line.strip():
            result = json.loads(line)
            tiers[str(result.get('key') or '').removesuffix(TIER_MARK)] = answer_text(result.get('response') or {})
    plan, listed, counts, log = [], [], Counter(), []
    for key, tier_text in sorted(tiers.items()):
        if key not in chosen or key not in asked:
            continue
        _, name, version, _, answer = chosen[key]
        prompt = asked[key]
        text, changed, kept = checked_tiers(answer, tier_text, prompt, name)
        if not changed:
            counts['no tier'] += 1
            continue
        if not kept:
            counts['tiers dropped by the checks'] += 1
            continue
        if key in large:
            listed.append((name, key, kept))
            counts['large: listed for review'] += 1
            continue
        counts['standard: tiers added'] += 1
        plan.append((key, name, version, prompt, text))
        log.append({'key': key, 'local_id': local_id, 'tiers': kept, 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')})
    print(f'{len(tiers)} tier answer(s): ' + ', '.join(f'{n} {what}' for what, n in counts.most_common()))
    for name, key, kept in listed:
        print(f'  large, for review: {name} (`{key}`): ' + '; '.join(kept))
    if not plan:
        return
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, ?, 'company-ai', 'tier-call', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, job.name, len(plan), now_ms()))
        run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, NULL)""",
                           [(local_id, key, name, version, prompt, answer, now_ms()) for key, name, version, prompt, answer in plan])
    claim_check.OUT.mkdir(exist_ok=True)
    with TIERS_LOG.open('a') as handle:
        handle.writelines(json.dumps(entry) + '\n' for entry in log)
    print(f'Handed {len(plan)} answer(s) with their tiers back to the server as {local_id}.')

REVIEWED_TIERS_PREFIX = 'jsfg-company-ai-tiers-reviewed-'


def release_tiers(path, dry_run=False):
    """The large employers' tiers that `tiers-published` only listed, after the hand read CLAUDE.md asks for. The file
    (experiments/2026-10-05_large_tiers_review.ipynb writes one) is JSON: [{"key", "tiers": [{"question", "level", "n"}],
    "note"}], the ranks the reader kept, each at the level its item shows (which may be lower than the one asked), the
    dropped ones left out, and a note of what was checked. Each employer's latest published answer gets those tiers, only
    where its own answers allow them, and the same checks as tiers-published; it then goes back to the server (applied
    within a minute), with the note in ai_batch_review. No model is asked: the strengths search behind each item is cached."""
    decisions = json.loads(Path(path).read_text())
    short = [d.get('key') for d in decisions if len(str(d.get('note') or '').strip()) < RELEASE_NOTE_MIN]
    if short:
        raise SystemExit(f'Say in each note what was checked against the sources (CLAUDE.md): {", ".join(map(str, short[:5]))}. Nothing released.')
    run = Run(large=False)
    published = published_answers(run.db)
    config = run.load_manifest()['tasks']['company-ai']
    search = config.get('searchFirst') or {}
    researcher = search_first.Researcher(RESEARCH_DIR, profile=search.get('profile'), provider=search.get('provider', 'parallel-fast'),
                                         one_request=search.get('oneRequest', False), public_records=PUBLIC_RECORD_SOURCES,
                                         evidence=search.get('evidence'))
    plan, counts, searched = [], Counter(), 0.0
    for decision in decisions:
        key, tiers = decision['key'], decision.get('tiers') or []
        if key not in published:
            counts['no published answer (renamed or dropped)'] += 1
            print(f'  {key}: no published answer: skipped')
            continue
        _, name, version, prompt, answer = published[key]
        prompt, _, cost = top_tiers.add_strengths(researcher, prompt, name, key)   # cached: the items the reader read
        searched += cost
        tier_text = json.dumps({'tiers': {k: v for tier in tiers for k, v in
                                          ((tier['question'], tier['level']), (f"{tier['question']}{top_tiers.SOURCE}", int(tier['n'])))}})
        text, changed, kept = checked_tiers(answer, tier_text, prompt, name)
        lost = [change for change in changed if change not in kept]
        if lost or len(changed) < len(tiers):
            print(f'  {name}: {len(tiers) - len(kept)} rank(s) no longer stand on its latest answer: ' + '; '.join(lost or ['its answers no longer allow them']))
        if not kept:
            counts['nothing stands'] += 1
            continue
        counts['released'] += 1
        plan.append((key, name, version, prompt, text, decision['note'] + (f' Not released, no longer standing: {"; ".join(lost)}.' if lost else '')))
        print(f'  {name}: ' + '; '.join(kept))
    researcher.save()
    print(', '.join(f'{n} {what}' for what, n in counts.most_common()) + (f'; ${searched:.2f} in searches' if searched else ''))
    if dry_run or not plan:
        print('Dry run: nothing released.' if dry_run else 'Nothing to release.')
        return
    local_id = f"{REVIEWED_TIERS_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, ?, 'company-ai', 'tier-call', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, local_id, len(plan), now_ms()))
        run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, NULL)""",
                           [(local_id, key, name, version, prompt, text, now_ms()) for key, name, version, prompt, text, _ in plan])
        run.db.executemany("""INSERT INTO ai_batch_review (local_id, task, key, employer_name, held_at_ms, status, reviewed_at_ms, note)
                              VALUES (?, 'company-ai', ?, ?, ?, 'released', ?, ?)""",
                           [(local_id, key, name, now_ms(), now_ms(), note) for key, name, _, _, _, note in plan])
    print(f'Released {len(plan)} answer(s) with their reviewed tiers as {local_id}.')


LEGAL_CHECK_PREFIX = 'jsfg-legal-check-'
LEGAL_CHECK_LOG = claim_check.OUT / 'legal_check.jsonl'


def legal_check_published(keys=(), every=False, max_spend=1.0, dry_run=False):
    """The legal check (claim_check.LEGAL_CHECK, 2026-10-03) on answers published before it: their most serious legal
    matter (moderate, serious or severe, as new answers' checks cover) is checked once more, now also for whether the
    employer is the one accused and how serious the matter is. An upheld matter's seriousness is stored with the answer,
    published again (the server applies it within a minute). A matter the employer isn't accused in changes nothing here:
    it is listed, to be asked again (reask). Checked by claim_check.LEGAL_MODEL, as new answers are. Live, in parallel;
    logged to claim_checks/legal_check.jsonl."""
    keys = {k.strip().lower() for k in keys if k.strip()}
    if not keys and not every:
        raise SystemExit('Say which: --keys a,b,c, or --all for every published answer.')
    run = Run(large=False)
    latest = {}
    for local_id, key, name, version, prompt, answer in run.db.execute(
            "SELECT local_id, key, employer_name, prompt_version, prompt, answer FROM ai_batch_items WHERE task = 'company-ai' "
            'AND applied_at_ms > 0 AND apply_error IS NULL AND answer IS NOT NULL ORDER BY answered_at_ms'):
        latest[key] = (local_id, name, version, prompt, answer)
    reviewed = {key for (key,) in run.db.execute('SELECT DISTINCT key FROM ai_batch_review')}
    todo = []
    for key, (local_id, name, version, prompt, answer) in latest.items():
        if not (every or key in keys):
            continue
        try:
            audit = (json.loads(answer).get('rubric') or {}).get('audit') or {}
            if audit.get(claim_check.SC.GRAVITY['question']):
                continue
            claims, evidence = claim_check.answer_claims(name, answer, prompt)
        except (ValueError, TypeError, KeyError):
            continue
        legal = next((c for c in claims if claim_check.is_legal_claim(c) and c['cited'] and any(n in evidence for n in c['cited'])), None)
        if legal:
            todo.append((key, name, version, prompt, answer, legal, evidence, claim_check.LEGAL_MODEL))
    estimate = len(todo) * claim_check.LEGAL_PRICE_PER_CHECK
    print(f'{len(todo)} published answer(s) with a moderate, serious or severe legal matter to check '
          f'({sum(1 for key, *_ in todo if key in reviewed)} large); about ${estimate:.2f}.')
    if dry_run or estimate > max_spend:
        print('Dry run: nothing sent.' if dry_run else f'That passes --max-spend ${max_spend:.2f}: nothing sent.')
        return
    import concurrent.futures
    claim_check.OUT.mkdir(exist_ok=True)
    cache_path = claim_check.OUT / 'verdicts.jsonl'
    cache = claim_check.load_cache(cache_path)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        verdicts = list(pool.map(lambda job: claim_check.verify(run.client, job[1], job[5], job[6], cache, cache_path, job[7]), todo))
    local_id = f"{LEGAL_CHECK_PREFIX}{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    stored, not_accused, other, log = [], [], Counter(), []
    for (key, name, version, prompt, answer, legal, evidence, model), verdict in zip(todo, verdicts):
        gravity = claim_check.legal_gravity([{**legal, 'verdict': verdict}])
        log.append({'key': key, 'employer': name, 'local_id': local_id, 'claim': legal['claim'], 'cited': legal['cited'], 'model': model,
                    'verdict': verdict, 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')})
        if gravity:
            stored.append((key, name, version, prompt, claim_check.with_gravity(answer, gravity), gravity))
        elif verdict.get('verdict') == 'not_accused':
            not_accused.append((key, name, legal['cited'], (verdict.get('reason') or '')[:160]))
        else:
            other[verdict.get('verdict')] += 1
    with LEGAL_CHECK_LOG.open('a') as out:
        out.writelines(json.dumps(row, ensure_ascii=False) + '\n' for row in log)
    if stored:
        with run.db:
            run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                              VALUES (?, NULL, 'company-ai', 'legal-check', ?, 'JOB_STATE_SUCCEEDED', ?, 1)""", (local_id, len(stored), now_ms()))
            run.db.executemany("""INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms, applied_at_ms)
                                  VALUES (?, 'company-ai', ?, ?, ?, ?, ?, ?, NULL)""",
                               [(local_id, key, name, version, prompt, answer, now_ms()) for key, name, version, prompt, answer, _ in stored])
    spent = sum((v or {}).get('cost') or 0 for v in verdicts)
    print(f"Seriousness stored and published again: {len(stored)} ({', '.join(f'{n} {g}' for g, n in Counter(g for *_, g in stored).most_common())}); "
          f"not upheld: {sum(other.values())} ({', '.join(f'{n} {v}' for v, n in other.most_common())}); spent about ${spent:.3f}.")
    if not_accused:
        print(f'{len(not_accused)} matter(s) the employer is not accused in (ask these again: reask KEY --note ...):')
        for key, name, cited, reason in not_accused:
            print(f'  {name} (`{key}`) {cited}: {reason}')


REVIEW_NOTE = """## A reviewer's note on an earlier answer
A person who read an earlier answer for this employer against its evidence found:
{note}
Answer again from the same evidence, taking this into account; everything else in the instructions still applies."""


def live_round(run, items):
    """Asks live and holds the answers again, as a batch job would: their claims and a second opinion are checked in Batch
    API jobs (send_checks; collected by finish_checks). items: [(key, name, prompt version, prompt)]."""
    config = run.load_manifest()['tasks']['company-ai']
    model = run.model_override or config['model']
    local_id = f"jsfg-company-ai-review-{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    with run.db:
        run.db.execute("""INSERT INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, collected)
                          VALUES (?, NULL, 'company-ai', ?, ?, 'LIVE_REVIEW', ?, 0)""", (local_id, model, len(items), now_ms()))
        run.db.executemany('INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt) VALUES (?, ?, ?, ?, ?, ?)',
                           [(local_id, 'company-ai', key, name, version, prompt) for key, name, version, prompt in items])
    rows = []
    for key, name, version, prompt in items:
        answer = ea.ask(run.client, model, main_prompt(prompt), config.get('systemInstruction'), False,
                        response_schema=config.get('responseSchema'), temperature=config.get('temperature', 0))
        run.spent['answers'] += ea.call_cost({**answer, 'model': model}) or 0
        run.large.setdefault(key, {'reasked': True})
        text = answer.get('text') or ''
        if text and TIER_CALL and ROLE_BLOCK.search(prompt):
            tiers = ea.ask(run.client, model, top_tiers.prompt(prompt, ROLE_BLOCK.search(prompt).group(0)), config.get('systemInstruction'), False,
                           response_schema=top_tiers.schema(), temperature=config.get('temperature', 0))
            run.spent['answers'] += ea.call_cost({**tiers, 'model': model}) or 0
            text, changed = top_tiers.merge(text, tiers.get('text'))
            if changed:
                run.log(f"  {name}: top tiers {'; '.join(changed)}")
        if text and IMPACT_CALL and ROLE_BLOCK.search(prompt):
            medals = ea.ask(run.client, model, impact_call.prompt(prompt, ROLE_BLOCK.search(prompt).group(0), summary=IMPACT_SUMMARY),
                            config.get('systemInstruction'), False, response_schema=impact_call.schema(IMPACT_SUMMARY), temperature=config.get('temperature', 0))
            run.spent['answers'] += ea.call_cost({**medals, 'model': model}) or 0
            text, changed = impact_call.merge(text, medals.get('text'), summary=IMPACT_SUMMARY)
            if changed:
                run.log(f"  {name}: medals {'; '.join(changed)}")
        rows.append((key, text, None if text else {'note': 'no answer text'}))
    rows = run.apply_pay_rule(local_id, rows)
    rows = run.apply_own_data(local_id, rows)
    held = run.hold_large(local_id, 'company-ai', {key for key, text, _ in rows if text})
    with run.db:
        for key, text, problem in rows:
            if text:
                run.db.execute('UPDATE ai_batch_items SET answer = ?, answered_at_ms = ?, applied_at_ms = ? WHERE local_id = ? AND key = ?',
                               (text, now_ms(), HELD if key in held else None, local_id, key))
            else:
                run.db.execute('UPDATE ai_batch_items SET error = ?, answered_at_ms = ? WHERE local_id = ? AND key = ?',
                               (json.dumps(problem)[:2000], now_ms(), local_id, key))
        run.db.execute("UPDATE ai_batch_jobs SET state = 'JOB_STATE_SUCCEEDED', collected = 1, finished_at_ms = ? WHERE local_id = ?", (now_ms(), local_id))
    if held:
        run.send_checks(local_id, held)


def todays_template(prompt):
    """A queued prompt (the template the server read at its last start, with the employer's role details) on today's template
    (PROMPT_TEMPLATE_FILE), with the same role details; as it was when either has no role details block."""
    role = ROLE_BLOCK.search(prompt or '')
    if not role or '## Research evidence' in prompt or not PROMPT_TEMPLATE_FILE.exists():
        return prompt
    template = PROMPT_TEMPLATE_FILE.read_text()
    return template.replace(ROLE_TEMPLATE, role.group(0)) if template.count(ROLE_TEMPLATE) == 1 else prompt


def current_prompt(prompt, profile=None):
    """A stored prompt with its template part rebuilt from today's prompt.txt (search_first.finish_prompt's layout): the same
    role details and evidence, today's rubric and rules (2026-10-03: a re-ask in review had kept the rubric of its first ask).
    A prompt without role details or evidence comes back as it was."""
    if '\n\n## Research evidence' not in prompt or not PROMPT_TEMPLATE_FILE.exists():
        return prompt
    head, tail = prompt.split('\n\n## Research evidence', 1)
    role, template = ROLE_BLOCK.search(head), PROMPT_TEMPLATE_FILE.read_text()
    if not role or template.count(ROLE_TEMPLATE) != 1:
        return prompt
    settings = search_first.RESEARCH_PROFILES.get(profile or '', (None, {}))[1]
    filled = template.replace(ROLE_TEMPLATE, role.group(0))
    filled = filled.replace(search_first.INVALID_JSON_LINE, settings.get('unidentified_line', search_first.UNIDENTIFIED_LINE)).rstrip()
    return filled + '\n\n## Research evidence' + tail


def reask(keys, note, session=None):
    """Asks again with the reviewer's note. A model answer is asked again live, from the same evidence; the new answer is held for
    review again once its claims and a second opinion are checked in Batch API jobs (this waits for them; `resume` collects them
    after a stop). No stricter second attempt: claims that fail show in the review.
    2026-10-27 (9.128.2): a HAND answer is not asked again here. Its key goes to the front of the score queue (queue_for_rerecord)
    and the next worker's full re-record renders the note as "Reviewer's findings to fix" (manual full_rerecord, {NOTE})."""
    if not note.strip():
        raise SystemExit('Say what the review found: --note "..."')
    run = Run()
    rows = held_rows(run.db, set(keys))
    if not rows:
        raise SystemExit('None of these keys has an answer held for review.')
    _gate(session, 'reask', [(row[0], row[2]) for row in rows])   # 2026-10-26: the role (evidence_gateway.authorise)
    hand = [row for row in rows if str(row[0]).startswith('hand-')]
    rows = [row for row in rows if not str(row[0]).startswith('hand-')]
    if hand and session:   # 2026-11-01 (manual 2.31.20): a reviewer's reask quotes the code of a fix it tried on the key
        quoted = set(FIX_CODE.findall(note))
        missing = [row[2] for row in hand if not (quoted & fix_attempt_codes(session, row[2]))]
        if missing:
            raise SystemExit('Try a fix before a reask: run `ai_batch.py fix KEY ...` with the options that settle the finding (--drop, --replace, --set, '
                             '--considered "N -", --helped, --chips, --set qualityOfLife.review_numbers=-, --set audit.organisation_size=unknown@-). Each fix '
                             'prints an attempt code (FA-xxxxx), saved or refused: quote it in the reask --note. No fix attempt by this session for: '
                             + ', '.join(missing) + '. Nothing reasked.')
    if hand:
        with run.db:
            for old_id, task, key, *_ in hand:
                run.db.execute("UPDATE ai_batch_review SET status = 'reasked', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = ? AND key = ?",
                               (now_ms(), note.strip(), old_id, task, key))
        import run_log   # 2026-10-27 (safeguards J)
        for old_id, task, key, *_ in hand:
            run_log.record('reask', session=session, key=key, local_id=old_id, outcome='queued for re-record')
        for key, outcome in queue_for_rerecord([row[2] for row in hand]).items():
            print(f'{key}: {outcome} (hand answer; its note goes to the next full re-record)')
    if not rows:
        return
    profile = ((run.load_manifest()['tasks'].get('company-ai') or {}).get('searchFirst') or {}).get('profile')
    items = []
    with run.db:
        for old_id, task, key, name, _held_at, size_json, *_rest, prompt in rows:
            run.large[key] = {**(json.loads(size_json or '{}') or {}), 'reasked': True}
            base = prompt.split("\n## A reviewer's note on an earlier answer")[0].split('\n' + claim_check.RETRY_MARKER)[0]
            base = current_prompt(base.split('\n' + claim_check.WINDOW_MARKER)[0].rstrip(), profile).rstrip()
            version = run.db.execute('SELECT prompt_version FROM ai_batch_items WHERE local_id = ? AND task = ? AND key = ?', (old_id, task, key)).fetchone()[0]
            items.append((key, name, version, base + '\n\n' + REVIEW_NOTE.format(note=note.strip()) + '\n'))
            run.db.execute("UPDATE ai_batch_review SET status = 'reasked', reviewed_at_ms = ?, note = ? WHERE local_id = ? AND task = ? AND key = ?",
                           (now_ms(), note, old_id, task, key))
    import run_log   # 2026-10-27 (safeguards J)
    for old_id, task, key, *_ in rows:
        run_log.record('reask', session=session, key=key, local_id=old_id, outcome='reasked')
    live_round(run, items)
    run.finish_checks()
    held = held_rows(run.db, set(keys))
    print(f"Asked again: {len(items)}; held for review again: {len(held)}; spent about ${sum(run.spent.values()):.3f}. "
          f"Review: python3 python/ai_batch.py review {' '.join(keys)}")


def queue_for_rerecord(keys):
    """9.128.2: puts hand-answer keys at the FRONT of the score queue for another full re-record (score_queue.requeue: a claim a
    worker holds is left alone, a finished key is opened again, a key with another held answer is left alone). Returns
    {key: what happened}."""
    tools = str(Path(__file__).resolve().parent / 'experiments' / 'tools')
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import score_queue   # the queue lives with the workers' tools; it imports hand_score, which imports this module
    return score_queue.requeue(list(keys))


REASK_NOTES_DB = None   # 9.128.2: where latest_reask_note reads the review table (None: CACHE_DB); tests point it at a temp file


def latest_reask_note(key):
    """9.128.2: the reviewer's note of the latest reask of KEY that no later hand answer for KEY has answered to ('' when none). The
    manual's full re-record shows it as "Reviewer's findings to fix" (manual.py, {NOTE})."""
    path = REASK_NOTES_DB or CACHE_DB
    if not Path(path).exists():
        return ''   # no review table here (a test's temporary setup): no note
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=60)
    try:
        row = db.execute("""SELECT note, reviewed_at_ms FROM ai_batch_review WHERE key = ? AND status = 'reasked' AND note IS NOT NULL
                            ORDER BY reviewed_at_ms DESC LIMIT 1""", (key,)).fetchone()
        if not row or not row[0]:
            return ''
        later = db.execute("SELECT 1 FROM ai_batch_items WHERE key = ? AND local_id LIKE 'hand-%' AND answered_at_ms > ? LIMIT 1",
                           (key, row[1] or 0)).fetchone()
        return '' if later else row[0]
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    resume_parser = commands.add_parser('resume')
    resume_parser.add_argument('--job-name', default='')
    send_parser = commands.add_parser('send')
    send_parser.add_argument('--keys', default='', help='comma-separated employer keys (lower-case names)')
    send_parser.add_argument('--keys-file', default='', help='a file of employer keys, one per line')
    send_parser.add_argument('--all', action='store_true', help="the queue's next requests (most open roles first)")
    send_parser.add_argument('--tasks', default='company-ai', help='comma-separated: company-ai, employer-classification')
    send_parser.add_argument('--batch-size', type=int, default=200)
    send_parser.add_argument('--jobs', type=int, default=1, help='jobs of --batch-size to send this run (they run side by side)')
    send_parser.add_argument('--max-spend', type=float, default=5.0, help='dollars; the run sends fewer requests rather than more')
    send_parser.add_argument('--dry-run', action='store_true')
    send_parser.add_argument('--wait-for-queue', type=int, default=0, help='seconds to wait for the server to queue --keys')
    send_parser.add_argument('--model', default='', help="override the task's model")
    send_parser.add_argument('--no-claim-check', action='store_true')
    send_parser.add_argument('--no-large-checks', action='store_true', help='treat every employer as standard (no hold)')
    send_parser.add_argument('--no-negative-gate', action='store_true', help="don't hold answers with findings against the employer for the two-model checks")
    send_parser.add_argument('--no-name-clash-check', action='store_true', help='skip the name-clash and agency checks (nothing held back)')
    send_parser.add_argument('--asks', type=int, default=1, help='company AI: ask each employer N times and keep the middle answer (N times the cost; see ASK_MARK)')
    send_parser.add_argument('--from-published', action='store_true',
                             help="--keys whose published prompt-8.0 answers the server made before this runner: ask them again (not queued)")
    send_parser.add_argument('--link-rot', action='store_true',
                             help="employers whose summaries cite a page found dead or changed (server's link check): ask them again")
    recheck_parser = commands.add_parser('recheck-summaries')
    recheck_parser.add_argument('--keys', default='', help='comma-separated employer keys')
    recheck_parser.add_argument('--all', action='store_true', help='every published answer (large employers aside)')
    recheck_parser.add_argument('--max-spend', type=float, default=5.0)
    recheck_parser.add_argument('--dry-run', action='store_true')
    rewrite_parser = commands.add_parser('rewrite-summaries')
    rewrite_parser.add_argument('--keys', default='', help='comma-separated employer keys')
    rewrite_parser.add_argument('--all', action='store_true', help='every published answer with a summary the check cut too far')
    rewrite_parser.add_argument('--max-spend', type=float, default=5.0)
    rewrite_parser.add_argument('--dry-run', action='store_true')
    legal_parser = commands.add_parser('legal-check', help="the legal check (who is accused, how serious) on published answers")
    legal_parser.add_argument('--keys', default='')
    legal_parser.add_argument('--all', action='store_true')
    legal_parser.add_argument('--max-spend', type=float, default=1.0)
    legal_parser.add_argument('--dry-run', action='store_true')
    pay_parser = commands.add_parser('apply-pay-rule')
    pay_parser.add_argument('--keys', default='', help='comma-separated employer keys')
    pay_parser.add_argument('--all', action='store_true', help='every published answer (reviewed employers aside)')
    pay_parser.add_argument('--max-spend', type=float, default=1.0)
    pay_parser.add_argument('--dry-run', action='store_true')
    area_parser = commands.add_parser('set-area', help="published answers' Area of Impact set by a reviewer (the owner's 8.29.0 rule)")
    area_parser.add_argument('--file', required=True, help='key<TAB>level<TAB>item<TAB>why lines')
    area_parser.add_argument('--dry-run', action='store_true')
    reapply_parser = commands.add_parser('reapply', help='published answers handed to the server again for scorecard v6 (no model cost)')
    reapply_parser.add_argument('--keys', default='')
    reapply_parser.add_argument('--all', action='store_true')
    reapply_parser.add_argument('--dry-run', action='store_true')
    gate_parser = commands.add_parser('gate-published', help="published standard employers with findings against them: asked again, through the negative-findings gate")
    gate_parser.add_argument('--keys', default='')
    gate_parser.add_argument('--all', action='store_true')
    gate_parser.add_argument('--max-spend', type=float, default=5.0)
    gate_parser.add_argument('--dry-run', action='store_true')
    quotes_parser = commands.add_parser('claim-quotes', help="the claim checker's quote behind each cited answer, for the citations drawer")
    quotes_parser.add_argument('--keys', default='')
    quotes_parser.add_argument('--all', action='store_true')
    quotes_parser.add_argument('--check', action='store_true', help='check the cited claims never checked (one Batch API job)')
    quotes_parser.add_argument('--max-spend', type=float, default=5.0)
    quotes_parser.add_argument('--dry-run', action='store_true')
    quotes_parser.add_argument('--resume-job', default=None, help='collect a claim-check job sent before (its batches/... name or display name) instead of sending one')
    tiers_parser = commands.add_parser('tiers-published', help='the top-tier call (8.35.0) for answers published before it; standard employers handed back, large ones listed')
    tiers_parser.add_argument('--keys', default='')
    tiers_parser.add_argument('--all', action='store_true')
    tiers_parser.add_argument('--max-spend', type=float, default=10.0)
    tiers_parser.add_argument('--dry-run', action='store_true')
    tiers_parser.add_argument('--resume', action='store_true', help='collect the last tier job sent instead of sending one')
    release_reapply_parser = commands.add_parser('release-reapply', help="the large employers' answers under today's code rules, after the hand read")
    release_reapply_parser.add_argument('file')
    release_reapply_parser.add_argument('--dry-run', action='store_true')
    release_tiers_parser = commands.add_parser('release-tiers', help="the large employers' tiers, after the hand read: a file of the kept ones with notes")
    release_tiers_parser.add_argument('file')
    release_tiers_parser.add_argument('--dry-run', action='store_true')
    denial_parser = commands.add_parser('recheck-rewrites')
    denial_parser.add_argument('--max-spend', type=float, default=1.0)
    denial_parser.add_argument('--dry-run', action='store_true')
    commands.add_parser('unhidden', help="live answers whose skipped claims (they hid when checked) need a full read now that they don't hide")
    review_parser = commands.add_parser('review', help='the review report of the held answers (all), or with KEYs the held answers printed to the screen (read-only, 2.0.0)')
    review_parser.add_argument('keys', nargs='*')
    review_parser.add_argument('--session', default='', help='2.0.0: the reviewer\'s evidence session (the hook names it; the read is not gated)')
    review_parser.add_argument('--page', type=int, default=None, help='2026-10-27: one page of a long review print (files.PAGE_SIZE characters)')
    fix_parser = commands.add_parser('fix', help='drop sentences from a held answer and write cut summaries again; it stays held')
    fix_parser.add_argument('key')
    fix_parser.add_argument('--local-id', default=None, help='only this held answer of the key (when it holds more than one)')
    fix_parser.add_argument('--session', default='', help='your evidence session (evidence_gateway.py session start), required (2026-10-26)')
    fix_parser.add_argument('--seal', default='', help="the seal line of a manual session's prompt (its first gated command)")
    fix_parser.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    fix_parser.add_argument('--note', default='', help="the fix's note: its `receipts:` line proves the items it settles or rewrites")
    fix_parser.add_argument('--drop', action='append', default=[])
    fix_parser.add_argument('--drop-failed', action='store_true')
    fix_parser.add_argument('--keep', action='append', default=[], help='a failed claim to keep (text in it): the check was wrong')
    fix_parser.add_argument('--unset', action='append', default=[], help='an answer to send back to its fallback, as score.question')
    fix_parser.add_argument('--rules', action='store_true', help="apply our own data and the completeness rules (reapply's, for a large employer)")
    fix_parser.add_argument('--replace', nargs=2, action='append', default=[], metavar=('OLD', 'NEW'),
                            help='summary text the reviewer words differently (OLD must appear once)')
    fix_parser.add_argument('--set', action='append', default=[], dest='settings', metavar='SCORE.QUESTION=LEVEL[@N]',
                            help='an answer the reviewer settled from the evidence, with the item it rests on; for a theme list, '
                                 'score.list=item@N re-cites or adds one item and item@- drops it; a medal\'s counted fact, '
                                 'score.question_fact=TEXT; a type fact, x.QUESTION=LEVEL@N (labour_relations, entity_kind, '
                                 'matter_tie, job_kind...; @0 its default, x.QUESTION=- removes it); a medal set to none_found '
                                 '(impact.reach=none_found) goes from the medals line, and code derives it again (Reach from helped:); '
                                 'a tag, tags=NAME@N (adds or re-cites it; NAME@- drops it)')
    fix_parser.add_argument('--staff', type=int, default=None, help="the answer's staff count, as the item its size line cites "
                            'states it (set the size first with --set audit.organisation_size=LEVEL@N); 0 removes it')
    fix_parser.add_argument('--considered', action='append', default=[], metavar='"N REASON"',
                            help="a hand answer's considered: entry for item N, replaced or added (N immaterial WHY, N duplicate_of K, "
                                 'N other_party ENTITY, N outside_rule RULE); repeatable')
    fix_parser.add_argument('--add', action='append', default=[], dest='adds', metavar='"audit::SENTENCE [N].::EXCERPT"',
                            help="add a sentence to a hand answer's summary (audit, impact or qol): it cites exactly one item as [N], with the words copied exactly from "
                                 'that item (4 to 40) as the support line; opened whole in this session first. Repeatable')
    fix_parser.add_argument('--chips', default=None, metavar='"cat1 cat2 cat3"',
                            help="a hand answer's impact chips line (category names from chips.py; padded with none), replaced")
    fix_parser.add_argument('--helped', default=None, metavar='"N UNIT@ITEM\"what\" scope=whole|part"',
                            help="a hand answer's helped: line, replaced (or `unknown`, `none`); Reach follows from it by the count rules")
    for name in ('release', 'discard', 'reask', 'reopen'):
        sub = commands.add_parser(name)
        sub.add_argument('keys', nargs='+')
        sub.add_argument('--note', default='')
        sub.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)   # 2026-10-27: a coordinator's act without a session
        sub.add_argument('--seal', default='', help="the seal line of a manual session's prompt (its first gated command)")
        if name == 'release':
            # 2026-10-26: a release proves its items' receipts (evidence_gateway.py): the note's `receipts:` line, a session
            sub.add_argument('--session', default='', help='your evidence session (evidence_gateway.py session start); required to release')
            sub.add_argument('--lines', default='', help='a changed-lines review: the comma-separated head tags or summary names checked '
                             '(only the items they cite need receipts); omit for a full read')
        if name != 'release':
            # 2026-10-26: the role is checked from the session (evidence_gateway.authorise); without one only a coordinator's shell
            sub.add_argument('--session', default='', help='your evidence session (evidence_gateway.py session start --who NAME --role ROLE)')
        if name != 'reopen':
            sub.add_argument('--local-id', default=None, help='only this held answer of the key (when it holds more than one)')
        if name == 'release':
            sub.add_argument('--drop', action='append', default=[], help='a summary sentence to drop first (text in it); repeatable')
            sub.add_argument('--drop-failed', action='store_true', help='drop the claims the check failed first')
            sub.add_argument('--keep', action='append', default=[], help='a failed claim to keep (text in it): the check was wrong')
            sub.add_argument('--unset', action='append', default=[], help='an answer to send back to its fallback, as score.question')
            sub.add_argument('--dry-run', action='store_true', help='say what would be dropped; release nothing')
            sub.add_argument('--ignore-failed-fix', action='store_true', help="release although the key's last fix failed (read it first)")
            sub.add_argument('--all-rows', action='store_true', help='release every held row of a key that holds two or more (each one read)')
    args = parser.parse_args(argv)
    coordinator_auth.set_why(getattr(args, 'why', ''))
    import evidence_gateway as eg_seal   # 2026-10-27 (O2): the seal of a manual session's first gated command
    eg_seal.set_request_seal(getattr(args, 'seal', ''))
    if args.command in ('release', 'fix', 'reask'):
        import stop_flag   # 2026-10-27: while the agents are stopped (sentinel.py), nothing is released, fixed or reasked
        stop_flag.check(args.command)
    with _scoped_to_local_id(getattr(args, 'local_id', None)):
        return _dispatch(args)


def _dispatch(args):
    if args.command == 'status':
        status()
    elif args.command == 'resume':
        resume(args.job_name)
    elif args.command == 'send':
        keys = [k for k in args.keys.split(',') if k.strip()]
        if args.keys_file:
            keys += [line.strip() for line in Path(args.keys_file).read_text().split('\n') if line.strip()]
        if args.link_rot:
            keys += [key for key in link_rot_keys() if key not in keys]
            if not keys:
                raise SystemExit('No employer is marked for a summary rewrite (the server reads the summaries\' links at each start).')
        send(keys, args.all, [t.strip() for t in args.tasks.split(',') if t.strip()], args.batch_size, args.jobs, args.max_spend, args.dry_run,
             args.wait_for_queue, args.model, not args.no_claim_check, not args.no_large_checks, not args.no_name_clash_check,
             args.from_published or args.link_rot, not args.no_negative_gate, args.asks)
    elif args.command == 'recheck-summaries':
        recheck_summaries([k for k in args.keys.split(',') if k.strip()], args.all, args.max_spend, args.dry_run)
    elif args.command == 'rewrite-summaries':
        rewrite_summaries([k for k in args.keys.split(',') if k.strip()], args.all, args.max_spend, args.dry_run)
    elif args.command == 'recheck-rewrites':
        recheck_rewrites(args.max_spend, args.dry_run)
    elif args.command == 'legal-check':
        legal_check_published(args.keys.split(','), every=args.all, max_spend=args.max_spend, dry_run=args.dry_run)
    elif args.command == 'reapply':
        reapply_published([k for k in args.keys.split(',') if k.strip()], args.all, args.dry_run)
    elif args.command == 'claim-quotes':
        claim_quotes_published([k for k in args.keys.split(',') if k.strip()], args.all, args.check, args.max_spend, args.dry_run, args.resume_job)
    elif args.command == 'tiers-published':
        tiers_published([k for k in args.keys.split(',') if k.strip()], args.all, args.max_spend, args.dry_run, args.resume)
    elif args.command == 'release-reapply':
        release_reapply(args.file, args.dry_run)
    elif args.command == 'release-tiers':
        release_tiers(args.file, args.dry_run)
    elif args.command == 'gate-published':
        gate_published([k for k in args.keys.split(',') if k.strip()], args.all, args.max_spend, args.dry_run)
    elif args.command == 'set-area':
        set_area_published(args.file, args.dry_run)
    elif args.command == 'apply-pay-rule':
        apply_pay_rule_published([k for k in args.keys.split(',') if k.strip()], args.all, args.max_spend, args.dry_run)
    elif args.command == 'unhidden':
        found = unhidden()
        for key, name, skipped in found:
            print(f'  {name} (`{key}`): {skipped} claims skipped while it hid; it no longer hides: reopen and read it in full')
        print(f'{len(found)} answer(s) to read in full.')
    elif args.command == 'review':
        # 2.0.0: `review KEY` prints the held answer to the screen (a reviewer's read; the report file is kept as every review is)
        # 2026-10-30: `review` with no KEY builds the report of EVERY held answer (a real, documented coordinator use) -- but a
        # reviewer session always has exactly one subject, and dropping the key by mistake silently falls into that expensive
        # path (found live: three separate reviewers burned 50-75% CPU for up to 2+ minutes this way, one found every ~5 min
        # check in a row). A reviewer who omits the key is refused fast, with its own subject named, instead.
        if not args.keys and args.session:
            import evidence_gateway as _eg   # 2026-10-30: _dispatch is its own function now (main()'s eg_seal is not in scope here)
            _db = _eg.connect()
            try:
                row = _db.execute('SELECT role, subject FROM sessions WHERE session = ?', (args.session,)).fetchone()
            finally:
                _db.close()
            if row and row[0] != 'coordinator' and row[1]:
                raise SystemExit(f'review: no KEY given; this session is for "{row[1]}" -- run `review "{row[1]}" --session {args.session}`')
        out = review(args.keys)
        if args.keys and out is not None:
            # 2026-10-27 (rv-batch9: a reviewer's 30K-character print was saved to a file its role may not read, and it released
            # nothing): a print longer than one page comes a page at a time, `page N of M` first, each page naming the next
            import files
            text = Path(out).read_text()
            parts = files.pages(text)
            if len(parts) == 1 and args.page in (None, 1):
                print(text)
            else:
                page = args.page or 1
                if not 1 <= page <= len(parts):
                    raise SystemExit(f'ai_batch.py review: page {page} is out of range (the print has {len(parts)} pages)')
                keys = ' '.join(f'"{k}"' for k in args.keys)
                print(f'page {page} of {len(parts)}\n' + parts[page - 1] +
                      (f'\n(page {page} of {len(parts)}: the next is `python3 python/ai_batch.py review {keys} --session {args.session or "S"} '
                       f'--page {page + 1}`; read every page)' if page < len(parts) else ''))
    elif args.command == 'release':
        release(args.keys, args.note, args.drop, args.drop_failed, args.keep, args.unset, args.dry_run, args.ignore_failed_fix, args.all_rows,
                session=args.session, lines=[x.strip() for x in args.lines.split(',') if x.strip()])
    elif args.command == 'fix':
        if not args.session:
            raise SystemExit('fix needs --session S (python3 python/evidence_gateway.py session start --who NAME) and a --note whose '
                             '`receipts:` line proves the items it settles (2026-10-26). Nothing changed.')
        fix(args.key, args.drop, args.drop_failed, args.keep, args.unset, [tuple(pair) for pair in args.replace], args.rules, args.settings,
            staff=args.staff, considered=args.considered, helped=args.helped, chips=args.chips, adds=args.adds, session=args.session, note=args.note)
    elif args.command == 'discard':
        discard(args.keys, args.note, session=args.session)
    elif args.command == 'reask':
        reask(args.keys, args.note, session=args.session)
    elif args.command == 'reopen':
        reopen(args.keys, args.note, session=args.session)


if __name__ == '__main__':
    main()
