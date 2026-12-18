"""Builds the golden dataset for testing employer-AI models and prompts: employers the current prompt version
(server/src/searching/SearchCompanyAiUnified.ts) has already scored, chosen so the three scores the site shows
(audit, impact, quality of life) each spread evenly across 0-100.

    python3 python/build_golden_dataset.py [--size 100] [--seed 7] [--out python/golden/employer_ai_golden.json]

Reads the server's cache database read-only. Each record keeps the employer's inputs (parsed from the prompt the
legacy answer came from), that full prompt, and the legacy answer's scores and summaries.

Prompt 8.0 answers overwrite the 7.0 records in the database (an employer keeps one answer), so the 7.0 records the Python
work fits and tests on are frozen in golden/legacy_7_0_snapshot.json.gz, and load_candidates() falls back to them:

    python3 python/build_golden_dataset.py --freeze      # freeze every employer the search_first_results runs use
"""
import argparse
import collections
import datetime
import gzip
import json
import random
import re
import sqlite3
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CACHE_DB = REPO / 'server' / 'cache' / 'scraped_jobs.sqlite'
PROMPT_VERSION = '7.0'
LEGACY_SNAPSHOT = REPO / 'python' / 'golden' / 'legacy_7_0_snapshot.json.gz'
# The server's calibration for this prompt version (UNIFIED_COMPANY_AI_SCORE_OFFSETS_BY_PROMPT_VERSION).
OFFSETS = {'audit': 2, 'impact': 5, 'qualityOfLife': 10}
# The model isn't stored per answer. Every commit up to 601ad4b20 (2026-09-26 19:05 UTC-7) defaulted to gemini-2.5-flash;
# the switch to gemini-3.8-flash came in uncommitted work after it, so a later answer could be either.
LEGACY_MODEL_SWITCH_MS = int(datetime.datetime(2026, 9, 27, 2, 5, tzinfo=datetime.timezone.utc).timestamp() * 1000)


def legacy_model(answered_ms):
    return 'gemini-2.5-flash' if answered_ms < LEGACY_MODEL_SWITCH_MS else 'gemini-2.5-flash or gemini-3.8-flash'


METRICS = ('audit', 'impact', 'qualityOfLife')
BINS = 10  # score ranges of 10 points: 0-9, 10-19, ... 90-100

ROLE = re.compile(
    r'## Role Details\n- Company: (?P<company>.*)\n- Location: (?P<location>.*)\n'
    r'- Job posting URL: (?P<source_url>.*) \(source: (?P<source>[^)\n]*)\)\n(?P<context>(?:- .*\n)*)')


def clamp(value):
    return max(0, min(100, round(value)))


def shown_scores(raw):
    """The scores the site shows, from the model's raw ones (getEffectiveUnifiedCompanyAiScores, hydrateAuditFields)."""
    audit = clamp(raw['companyQuality'] + OFFSETS['audit'])
    red_flags = clamp(raw['redFlags'])
    return {
        'audit': clamp((audit + (100 - red_flags)) / 2),
        'impact': clamp(raw['impactScore'] + OFFSETS['impact']),
        'qualityOfLife': clamp(raw['employeeQualityOfLifeScore'] + OFFSETS['qualityOfLife']),
    }


def score_bin(score):
    return min(BINS - 1, score // (100 // BINS))


def _candidate(key, name, prompt, raw, summaries, location_fallback, updated_at_ms):
    """A candidate record from a 7.0 answer, or the reason it can't be one."""
    role = ROLE.search(prompt or '')
    if not role:
        return 'prompt has no role details'
    if not any(raw.values()):
        return 'all scores 0 (no answer)'
    inputs = {field: role.group(field).strip() for field in ('company', 'location', 'source_url', 'source')}
    inputs['employer_context'] = role.group('context').strip()
    return {
        'employer_key': key,
        'name': name,
        'inputs': inputs,
        'legacy': {
            'model': legacy_model(updated_at_ms),
            'prompt_version': PROMPT_VERSION,
            'raw_scores': raw,
            'scores': shown_scores(raw),
            'summaries': summaries,
            'location_fallback': location_fallback or '',
            'answered_at': datetime.datetime.fromtimestamp(updated_at_ms / 1000, datetime.timezone.utc).isoformat(timespec='seconds'),
            'prompt': prompt,
        },
    }


def load_candidates(snapshot=True):
    """Every employer with a 7.0 answer: the database's, then (snapshot=True) frozen ones whose record a later prompt
    has since overwritten."""
    db = sqlite3.connect(f'file:{CACHE_DB}?mode=ro', uri=True, timeout=60)
    rows = db.execute("""
      SELECT employer_key, name, ai_prompt, ai_score, ai_red_flag_score, ai_impact_score, employee_qol_score,
             ai_summary, ai_impact_summary, employee_qol_summary, location_fallback,
             COALESCE((SELECT l.updated_at_ms FROM llm_answer_cache l WHERE l.question = ai_prompt AND l.prompt_version = e.prompt_version), updated_at_ms)
      FROM scraped_employer_cache e
      WHERE prompt_version = ? AND ai_prompt IS NOT NULL AND ai_summary != '' AND ai_impact_summary != '' AND employee_qol_summary != ''
    """, (PROMPT_VERSION,)).fetchall()
    candidates, skipped = [], collections.Counter()
    for (key, name, prompt, quality, red_flags, impact, qol, audit_summary, impact_summary, qol_summary,
         location_fallback, updated_at_ms) in rows:
        raw = {'companyQuality': quality, 'redFlags': red_flags, 'impactScore': impact, 'employeeQualityOfLifeScore': qol}
        summaries = {'audit': audit_summary, 'impact': impact_summary, 'qualityOfLife': qol_summary}
        record = _candidate(key, name, prompt, raw, summaries, location_fallback, updated_at_ms)
        if isinstance(record, str):
            skipped[record] += 1
        else:
            candidates.append(record)
    if snapshot and LEGACY_SNAPSHOT.exists():
        have = {c['employer_key'] for c in candidates}
        frozen = [c for c in json.loads(gzip.decompress(LEGACY_SNAPSHOT.read_bytes()))['records'] if c['employer_key'] not in have]
        candidates += frozen
    return candidates, skipped


ANSWER_FENCE = re.compile(r'^```(?:json)?\s*|\s*```\s*$')


def from_answer_cache(db, key, name):
    """An overwritten employer's 7.0 record rebuilt from its answer in llm_answer_cache (kept by the prompt it answered),
    or None if there isn't exactly one."""
    rows = db.execute("SELECT question, answer, updated_at_ms FROM llm_answer_cache WHERE prompt_version = ? AND question LIKE ?",
                      (PROMPT_VERSION, f'%## Role Details\n- Company: {name}\n%')).fetchall()
    if len(rows) != 1:
        return None
    prompt, answer, updated_at_ms = rows[0]
    try:
        value = json.loads(ANSWER_FENCE.sub('', answer.strip()))
        audit, impact, qol = value['audit'], value['impact'], value['qualityOfLife']
        raw = {'companyQuality': audit['companyQuality'], 'redFlags': audit['redFlags'], 'impactScore': impact['impactScore'],
               'employeeQualityOfLifeScore': qol['employeeQualityOfLifeScore']}
        summaries = {'audit': audit['summary'], 'impact': impact['impactSummary'], 'qualityOfLife': qol['employeeQualityOfLifeSummary']}
    except (ValueError, KeyError, TypeError):
        return None
    record = _candidate(key, name, prompt, raw, summaries, value.get('location_fallback'), updated_at_ms)
    return None if isinstance(record, str) else record


def freeze(keys):
    """Writes LEGACY_SNAPSHOT: the 7.0 records of these employers (from the database, or rebuilt from the answer cache
    once overwritten), merged with what it already holds."""
    held = {}
    if LEGACY_SNAPSHOT.exists():
        held = {c['employer_key']: c for c in json.loads(gzip.decompress(LEGACY_SNAPSHOT.read_bytes()))['records']}
    live = {c['employer_key']: c for c in load_candidates(snapshot=False)[0]}
    db = sqlite3.connect(f'file:{CACHE_DB}?mode=ro', uri=True, timeout=60)
    rebuilt, missing = 0, 0
    for key in sorted(set(keys)):
        if key in live:
            held[key] = live[key]
        elif key not in held:
            row = db.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            record = from_answer_cache(db, key, row[0]) if row else None
            if record:
                held[key], rebuilt = record, rebuilt + 1
            else:
                missing += 1
    LEGACY_SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    payload = {'meta': {'frozen_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'prompt_version': PROMPT_VERSION,
                        'source': 'server/cache/scraped_jobs.sqlite: scraped_employer_cache, or llm_answer_cache once overwritten'},
               'records': sorted(held.values(), key=lambda c: c['employer_key'])}
    LEGACY_SNAPSHOT.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False).encode(), mtime=0))
    print(f'Froze {len(held)} 7.0 records to {LEGACY_SNAPSHOT} ({rebuilt} rebuilt from the answer cache; {missing} wanted with no 7.0 answer)')


def run_keys():
    """Every employer the Python runs (search_first_results/*.jsonl) answered."""
    keys = set()
    for path in (REPO / 'python' / 'search_first_results').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            try:
                key = json.loads(line).get('employer_key')
            except ValueError:
                continue
            if key:
                keys.add(key)
    return keys


def select(candidates, size, seed):
    """Greedy: each pick is the candidate whose three score ranges are the most under-filled, so every metric's
    histogram fills evenly. Ranges with fewer candidates than their share leave it to the others."""
    rng = random.Random(seed)
    rng.shuffle(candidates)
    available = {metric: collections.Counter(score_bin(c['legacy']['scores'][metric]) for c in candidates) for metric in METRICS}
    targets = {}
    for metric in METRICS:
        per_bin = {b: 0 for b in range(BINS)}
        remaining, open_bins = size, [b for b in range(BINS) if available[metric][b] > 0]
        while remaining > 0 and open_bins:
            share = max(1, remaining // len(open_bins))
            for b in list(open_bins):
                take = min(share, available[metric][b] - per_bin[b], remaining)
                per_bin[b] += take
                remaining -= take
                if per_bin[b] >= available[metric][b]:
                    open_bins.remove(b)
                if remaining == 0:
                    break
        targets[metric] = per_bin
    counts = {metric: collections.Counter() for metric in METRICS}
    chosen, seen_names = [], set()
    pool = list(candidates)
    while len(chosen) < size and pool:
        def need(candidate):
            return sum(max(0, targets[m][score_bin(candidate['legacy']['scores'][m])] - counts[m][score_bin(candidate['legacy']['scores'][m])]) for m in METRICS)
        best = max(pool, key=need)
        pool.remove(best)
        if best['name'].lower() in seen_names:
            continue
        seen_names.add(best['name'].lower())
        chosen.append(best)
        for m in METRICS:
            counts[m][score_bin(best['legacy']['scores'][m])] += 1
    return chosen, targets


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--size', type=int, default=100)
    parser.add_argument('--seed', type=int, default=7)
    parser.add_argument('--out', default=str(REPO / 'python' / 'golden' / 'employer_ai_golden.json'))
    parser.add_argument('--freeze', action='store_true', help='freeze the 7.0 records of every employer the Python runs use, and stop')
    args = parser.parse_args()
    if args.freeze:
        freeze(run_keys())
        return

    candidates, skipped = load_candidates()
    print(f'{len(candidates)} scored employers to choose from (prompt {PROMPT_VERSION}); skipped {dict(skipped)}')
    chosen, targets = select(candidates, args.size, args.seed)
    histograms = {m: [sum(1 for c in chosen if score_bin(c['legacy']['scores'][m]) == b) for b in range(BINS)] for m in METRICS}
    for m in METRICS:
        print(f'{m:14} per 10-point range: {histograms[m]}')
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        'meta': {
            'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
            'source': 'server/cache/scraped_jobs.sqlite, scraped_employer_cache',
            'prompt_version': PROMPT_VERSION,
            'legacy_models': dict(collections.Counter(c['legacy']['model'] for c in chosen)),
            'score_offsets': OFFSETS,
            'scores': 'audit = (companyQuality + offset + (100 - redFlags)) / 2; impact and qualityOfLife = raw + offset; all clamped to 0-100',
            'selection': f'{args.size} of {len(candidates)} with each metric spread evenly over 10-point ranges (seed {args.seed})',
            'histograms': histograms,
        },
        'records': chosen,
    }, indent=1, ensure_ascii=False))
    print(f'Wrote {len(chosen)} records to {out}')


if __name__ == '__main__':
    main()
