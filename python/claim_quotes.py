"""The exact passage behind each medal (the owner's ask, 2026-10-05: "make it so that the medal citations cite the exact
block of text used to derive the medal score rather than just the first few sentences of the citation blurb").

The model's answer names the evidence item behind each answer, not the sentence. The claim checker reads that item and,
when it finds the answer supported, quotes the passage that supports it (claim_check.verification_request; its verdicts
are cached in claim_checks/verdicts.jsonl). This keeps those quotes per employer, answer and item in the `claim_quotes`
table, which the server reads when it serves the scorecard tray (server/src/searching/scorecard/Citations.ts):

- a quote is kept only when the checker found the answer supported (or partly) and the quote appears word for word in
  the item the model read (so nothing reworded is shown as a quote);
- an answer the checker hasn't read gets none here: `ai_batch.py claim-quotes --check` sends those claims as one Batch
  API job (about $0.0003 a claim); the server falls back to the passage it matches itself, labelled as such.

    python3 python/ai_batch.py claim-quotes --all [--check --max-spend 5] [--dry-run]
"""
from __future__ import annotations

import re
import time

import claim_check

TABLE = """CREATE TABLE IF NOT EXISTS claim_quotes (
    employer_key TEXT NOT NULL,
    item TEXT NOT NULL,          -- score.question, or score.list:item ("qualityOfLife.praise_themes:good_pay")
    n INTEGER NOT NULL,          -- the evidence item the answer cites
    quote TEXT NOT NULL,
    verdict TEXT NOT NULL,
    stored_at_ms INTEGER NOT NULL,
    PRIMARY KEY (employer_key, item, n)
)"""
MAX_QUOTE = 500   # the citations drawer's excerpt length (the owner's choice, ScrapingPolicy.md; 300 until 2026-10-05's "moderately longer")
SUPPORTED = ('supported', 'partly_supported')   # 'partially_supported' until 9.2.1 matched no verdict, dropping partly upheld quotes


def plain(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip().lower()


def answer_claims(name, answer, prompt):
    """[(claim, evidence)] for every cited answer and list item of an answer (summaries left out)."""
    claims, evidence = claim_check.answer_claims(name, answer, prompt, thorough=True)
    return [claim for claim in claims if claim.get('kind') == 'answer' and claim.get('cited')], evidence


def quotes_for(name, answer, prompt, cache, model):
    """([(item, n, quote, verdict)] from cached verdicts, [(cache key, check prompt, schema, claim)] not checked yet)."""
    found, unchecked = [], []
    claims, evidence = answer_claims(name, answer, prompt)
    for claim in claims:
        key, check_prompt, schema = claim_check.verification_request(name, claim, evidence, model)
        verdict = cache.get(key)
        if not verdict and claim.get('legacy_claim'):
            # A medal checked before 9.2.1 is cached under its old wording (claim_check.medal_claim_text).
            verdict = cache.get(claim_check.verification_request(name, {**claim, 'claim': claim['legacy_claim']}, evidence, model)[0])
        if not verdict:
            unchecked.append((key, check_prompt, schema, claim))
            continue
        quote = str(verdict.get('quote') or '').strip()
        if verdict.get('verdict') not in SUPPORTED or not quote:
            continue
        for n in claim['cited']:
            item = evidence.get(n) or {}
            if plain(quote) and plain(quote) in plain(item.get('text')):
                found.append((f"{claim['score']}.{claim['key']}", n, quote[:MAX_QUOTE], verdict['verdict']))
                break
    return found, unchecked


def store(db, employer_key, rows):
    """Replaces an employer's stored quotes with these."""
    db.execute(TABLE)
    db.execute('DELETE FROM claim_quotes WHERE employer_key = ?', (employer_key,))
    now = int(time.time() * 1000)
    db.executemany('INSERT OR REPLACE INTO claim_quotes (employer_key, item, n, quote, verdict, stored_at_ms) VALUES (?, ?, ?, ?, ?, ?)',
                   [(employer_key, item, n, quote, verdict, now) for item, n, quote, verdict in rows])
