"""Employer-AI test helpers for ai_model_testing.ipynb: the server's prompt filling, answer parsing and score
calibration (server/src/searching/SearchCompanyAiUnified.ts) in Python, and cached model runs over the golden
dataset (build_golden_dataset.py). Keep the ports in step with the server when it changes."""
import concurrent.futures
import datetime
import hashlib
import json
import re
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SERVER_PROMPT = REPO / 'server' / 'prompts' / 'unified_company_ai_prompt.txt'
SYSTEM_INSTRUCTION = 'You are a strict due-diligence and scoring assistant. Output JSON only.'
METRICS = ('audit', 'impact', 'qualityOfLife')

# ── Prices (USD, paid tier, standard not batch) from https://ai.google.dev/gemini-api/docs/pricing, 2026-09-29 ─
# Per million tokens; thinking tokens are billed as output. The Batch API costs half. 3.8 Flash's prices double
# on 2027-01-01. Google Search grounding: 5,000 searches a month free (all Gemini 3 models together), then $14 per
# 1,000; costs here count every search, as if the free allowance were used up.
PRICES = {
    'gemini-3.5-flash-lite': {'input': 0.30, 'output': 2.50},
    'gemini-3.1-flash-lite': {'input': 0.25, 'output': 1.50},
    'gemini-3.8-flash': {'input': 0.75, 'output': 3.75},
    'gemini-3.5-flash': {'input': 1.50, 'output': 9.00},
    'gemini-2.5-flash': {'input': 0.30, 'output': 2.50},   # the legacy scores' model; its grounding is billed per prompt, not per query
}
SEARCH_PRICE = 14 / 1000

# ── Prompt ──────────────────────────────────────────────────────────────────────────────────────
OPTIONAL_PLACEHOLDERS = {'{{TITLE}}', '{{DESCRIPTION}}', '{{EMPLOYER_CONTEXT}}'}


def fill_template(template, inputs):
    """buildUnifiedCompanyAiPrompt: each {{PLACEHOLDER}} once; an empty optional one goes with its line break."""
    replacements = {
        'COMPANY': inputs.get('company', ''),
        'TITLE': inputs.get('title', ''),
        'LOCATION': inputs.get('location', ''),
        'SOURCE_URL': inputs.get('source_url', ''),
        'SOURCE': inputs.get('source', ''),
        'DESCRIPTION': inputs.get('description', ''),
        'EMPLOYER_CONTEXT': inputs.get('employer_context', ''),
    }
    prompt = template
    for key, value in replacements.items():
        placeholder = '{{' + key + '}}'
        if not value and f'\n{placeholder}' in prompt and placeholder in OPTIONAL_PLACEHOLDERS:
            prompt = prompt.replace(f'\n{placeholder}', '', 1)
        elif placeholder not in prompt:
            if placeholder not in OPTIONAL_PLACEHOLDERS:
                raise ValueError(f'prompt template is missing {placeholder}')
        else:
            prompt = prompt.replace(placeholder, value, 1)
    return prompt


def prompt_for(record, prompt_source):
    """A record's prompt: None = its legacy prompt word for word; else a template (file path or text)."""
    if prompt_source is None:
        return record['legacy']['prompt']
    template = Path(prompt_source).read_text() if '{{COMPANY}}' not in str(prompt_source) else str(prompt_source)
    return fill_template(template, record['inputs'])


# ── Answer parsing (parseUnifiedCompanyAiResponse) ───────────────────────────────────────────────
def _balanced_objects(text):
    blocks, depth, start, in_string, escaped = [], 0, -1, False, False
    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == '{':
            if depth == 0:
                start = i
            depth += 1
        elif ch == '}' and depth > 0:
            depth -= 1
            if depth == 0 and start != -1:
                blocks.append(text[start:i + 1])
                start = -1
    return blocks


def _closes_string(text, at):
    while at < len(text) and text[at].isspace():
        at += 1
    if at >= len(text) or text[at] in '}]:':
        return True
    if text[at] != ',':
        return False
    after = at + 1
    while after < len(text) and text[after].isspace():
        after += 1
    return after >= len(text) or re.match(r'["{\[\d\-tfn]', text[after]) is not None


def escape_stray_quotes(text):
    """escapeStrayQuotesInJson: quotes (and raw newlines) inside a string that don't end it get escaped."""
    out, in_string, i = [], False, 0
    while i < len(text):
        ch = text[i]
        if not in_string:
            in_string = ch == '"'
            out.append(ch)
        elif ch == '\\':
            out.append(ch + (text[i + 1] if i + 1 < len(text) else ''))
            i += 1
        elif ch in '\n\r\t':
            out.append({'\n': '\\n', '\r': '\\r', '\t': '\\t'}[ch])
        elif ch == '"':
            if _closes_string(text, i + 1):
                in_string = False
                out.append(ch)
            else:
                out.append('\\"')
        else:
            out.append(ch)
        i += 1
    return ''.join(out)


def _score(value):
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return clamp(value)
    if isinstance(value, str):
        try:
            return clamp(float(value.replace('%', '').strip()))
        except ValueError:
            return 0
    return 0


def _payload(value):
    """parseUnifiedPayload: all three sections with their summaries, or None."""
    if not isinstance(value, dict):
        return None
    audit, impact = value.get('audit'), value.get('impact')
    qol = value.get('qualityOfLife') or value.get('quality_of_life') or value.get('qol')
    if not isinstance(audit, dict) or not isinstance(impact, dict) or not isinstance(qol, dict):
        return None
    first = lambda *values: next((v for v in values if v is not None), None)
    parsed = {
        'raw_scores': {
            'companyQuality': _score(first(audit.get('companyQuality'), value.get('companyQuality'), audit.get('jobQuality'), value.get('jobQuality'))),
            'redFlags': _score(first(audit.get('redFlags'), value.get('redFlags'))),
            'impactScore': _score(first(impact.get('impactScore'), impact.get('score'), value.get('impactScore'))),
            'employeeQualityOfLifeScore': _score(first(qol.get('employeeQualityOfLifeScore'), qol.get('score'), value.get('employeeQualityOfLifeScore'))),
        },
        'summaries': {
            'audit': str(first(audit.get('summary'), value.get('auditSummary'), value.get('summary')) or '').strip(),
            'impact': str(first(impact.get('impactSummary'), impact.get('summary'), value.get('impactSummary')) or '').strip(),
            'qualityOfLife': str(first(qol.get('employeeQualityOfLifeSummary'), qol.get('summary'), value.get('employeeQualityOfLifeSummary')) or '').strip(),
        },
        'location_fallback': str(first(value.get('location_fallback'), value.get('locationFallback')) or '').strip(),
    }
    return parsed if all(parsed['summaries'].values()) else None


def parse_answer(text):
    """The server's parse of a model answer: fenced blocks, balanced objects, outermost braces; then with repairs."""
    text = text or ''
    candidates = [re.sub(r'```(?:json)?|```', '', block, flags=re.I).strip() for block in re.findall(r'```(?:json)?\s*[\s\S]*?```', text, re.I)]
    candidates = [c for c in candidates if c] + _balanced_objects(text)
    first, last = text.find('{'), text.rfind('}')
    if first != -1 and last > first:
        candidates.append(text[first:last + 1])
    for repair in (False, True):
        for candidate in candidates:
            try:
                parsed = _payload(json.loads(escape_stray_quotes(candidate) if repair else candidate))
            except (ValueError, RecursionError):
                continue
            if parsed:
                return parsed
    return None


# ── Scores ──────────────────────────────────────────────────────────────────────────────────────
def clamp(value):
    return max(0, min(100, round(value))) if value == value else 0


def shown_scores(raw, offsets):
    """The scores the site shows (getEffectiveUnifiedCompanyAiScores, then hydrateAuditFields' final audit)."""
    audit = clamp(raw['companyQuality'] + offsets['audit'])
    return {
        'audit': clamp((audit + (100 - clamp(raw['redFlags']))) / 2),
        'impact': clamp(raw['impactScore'] + offsets['impact']),
        'qualityOfLife': clamp(raw['employeeQualityOfLifeScore'] + offsets['qualityOfLife']),
    }


# ── Model calls ─────────────────────────────────────────────────────────────────────────────────
class CreditsExhausted(RuntimeError):
    """Gemini's 402 'prepayment credits depleted': every run stops, as the server's AI does."""


def read_api_key():
    import os
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    env_file = REPO / 'server' / '.env'
    if not key and env_file.exists():
        for line in env_file.read_text().split('\n'):
            match = re.match(r'\s*GEMINI_API_KEY\s*=\s*(.*?)\s*$', line)
            if match:
                key = match.group(1).strip().strip('"').strip("'")
    if not key:
        raise RuntimeError('No GEMINI_API_KEY in the environment or server/.env')
    return key


def ask(client, model, prompt, system_instruction, google_search, max_retries=2, response_schema=None, thinking_level=None, temperature=None):
    """One live answer: its text, token use, web search queries, and how long it took. temperature: None leaves the
    model's default (1.0 for Gemini). Under the agent's cap (agent_budget.py) it's checked first and recorded after."""
    import agent_budget
    agent_budget.guard(0.05, f'a live {model} call')
    reply = _ask(client, model, prompt, system_instruction, google_search, max_retries, response_schema, thinking_level, temperature)
    if agent_budget.cap() is not None:
        agent_budget.charge(call_cost({**reply, 'model': model}) or 0, f'live {model} call')
    return reply


def _ask(client, model, prompt, system_instruction, google_search, max_retries=2, response_schema=None, thinking_level=None, temperature=None):
    from google.genai import types
    config = types.GenerateContentConfig(
        system_instruction=system_instruction or None,
        tools=[types.Tool(google_search=types.GoogleSearch())] if google_search else None,
    )
    if response_schema is not None:
        # JSON mode: the answer is valid JSON of this shape (not possible with the Google Search tool).
        config.response_mime_type = 'application/json'
        config.response_schema = response_schema
    if thinking_level:
        # 'minimal' / 'low' / 'medium' / 'high' (Gemini 3 models); None leaves the model's default.
        config.thinking_config = types.ThinkingConfig(thinking_level=thinking_level.upper())
    if temperature is not None:
        config.temperature = temperature
    for attempt in range(max_retries + 1):
        started = time.time()
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
        except Exception as error:  # noqa: BLE001 - the SDK raises several error types
            message = str(error)
            if '402' in message or 'prepayment' in message.lower():
                raise CreditsExhausted(message) from error
            if attempt == max_retries:
                raise
            time.sleep(30 if '429' in message else 5 * (attempt + 1))
            continue
        candidate = (response.candidates or [None])[0]
        parts = (candidate.content.parts if candidate and candidate.content else None) or []
        text = '\n'.join(part.text for part in parts if getattr(part, 'text', None) and not getattr(part, 'thought', False)).strip()
        grounding = getattr(candidate, 'grounding_metadata', None) if candidate else None
        web_search_queries = list(getattr(grounding, 'web_search_queries', None) or [])
        usage = response.usage_metadata
        return {
            'text': text,
            'seconds': round(time.time() - started, 1),
            'searches': len(web_search_queries),
            'web_search_queries': web_search_queries,
            'prompt_tokens': getattr(usage, 'prompt_token_count', None),
            'output_tokens': getattr(usage, 'candidates_token_count', None),
            'thinking_tokens': getattr(usage, 'thoughts_token_count', None),
            # Search results fed back to the model: billed as input.
            'tool_tokens': getattr(usage, 'tool_use_prompt_token_count', None),
            'finish_reason': str(getattr(candidate, 'finish_reason', '') or ''),
        }


def call_cost(row, prices=None, search_price=SEARCH_PRICE):
    """What one answered call cost in USD: tokens at the model's prices, plus its searches. None for a failed call
    or a model without prices (add it to PRICES)."""
    price = (prices or PRICES).get(row.get('model'))
    if row.get('error') or not price or row.get('prompt_tokens') is None:
        return None
    tokens_in = (row.get('prompt_tokens') or 0) + (row.get('tool_tokens') or 0)
    tokens_out = (row.get('output_tokens') or 0) + (row.get('thinking_tokens') or 0)
    return round(tokens_in / 1e6 * price['input'] + tokens_out / 1e6 * price['output'] + (row.get('searches') or 0) * search_price, 6)


def all_calls(results_dir):
    """Every call the notebook has made (all runs, all prompts), with its cost."""
    calls = []
    for path in sorted(Path(results_dir).glob('*.jsonl')):
        for line in path.read_text().split('\n'):
            if line.strip():
                row = json.loads(line)
                row['cost'] = call_cost(row)
                calls.append(row)
    return calls


def spread(legacy, new):
    """How a run's scores spread compared with the legacy ones: the slope of new on legacy (below 1: pulled toward
    the middle; above 1: pushed out to the edges), standard deviations, and the shares of extreme (<=20 or >=80) and
    middling (40-60) scores."""
    import numpy as np
    legacy, new = np.asarray(legacy, dtype=float), np.asarray(new, dtype=float)
    slope = float(np.polyfit(legacy, new, 1)[0]) if len(legacy) >= 3 and legacy.std() > 0 else float('nan')
    extreme = lambda v: float(np.mean((v <= 20) | (v >= 80)))
    middle = lambda v: float(np.mean((v >= 40) & (v <= 60)))
    return {
        'slope': round(slope, 2),
        'std legacy': round(float(legacy.std()), 1), 'std new': round(float(new.std()), 1),
        'mean legacy': round(float(legacy.mean()), 1), 'mean new': round(float(new.mean()), 1),
        'extremes legacy': f'{extreme(legacy):.0%}', 'extremes new': f'{extreme(new):.0%}',
        'middle legacy': f'{middle(legacy):.0%}', 'middle new': f'{middle(new):.0%}',
        'drift': 'toward the middle' if slope < 0.85 else 'out to the edges' if slope > 1.15 else 'about the same',
    }


def prompt_hash(prompt, model, system_instruction, google_search):
    return hashlib.sha256(json.dumps([prompt, model, system_instruction, google_search]).encode()).hexdigest()[:16]


def load_results(path):
    results = {}
    if Path(path).exists():
        for line in Path(path).read_text().split('\n'):
            if line.strip():
                row = json.loads(line)
                results[(row['employer_key'], row['hash'])] = row
    return results


def run(client, records, run_config, prompt_source, results_dir, system_instruction, google_search, concurrency=4, log=print):
    """Asks run_config['model'] about every record, keeping each answer in results_dir/<run name>.jsonl; a record
    already answered for this exact prompt, model and settings is not asked again (no second payment)."""
    path = Path(results_dir) / f"{run_config['name']}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = load_results(path)
    todo = []
    for record in records:
        prompt = prompt_for(record, prompt_source)
        key = (record['employer_key'], prompt_hash(prompt, run_config['model'], system_instruction, google_search))
        # A call that failed (not an unusable answer, which was paid for) is asked again.
        if key not in done or done[key].get('error'):
            todo.append((record, prompt, key[1]))
    log(f"{run_config['name']}: {len(records) - len(todo)} answered before, {len(todo)} to ask {run_config['model']}")
    lock, stop = threading.Lock(), threading.Event()

    def one(item):
        record, prompt, digest = item
        if stop.is_set():
            return
        row = {'employer_key': record['employer_key'], 'name': record['name'], 'hash': digest, 'run': run_config['name'],
               'model': run_config['model'], 'asked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
        try:
            row.update(ask(client, run_config['model'], prompt, system_instruction, google_search))
        except CreditsExhausted as error:
            stop.set()
            log(f'Gemini credits are used up: stopping every run ({str(error)[:120]})')
            return
        except Exception as error:  # noqa: BLE001
            row['error'] = str(error)[:500]
        with lock:
            with path.open('a') as out:
                out.write(json.dumps(row, ensure_ascii=False) + '\n')

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        for count, _ in enumerate(pool.map(one, todo), start=1):
            if count % 10 == 0:
                log(f"  {run_config['name']}: {count}/{len(todo)}")
    if stop.is_set():
        raise CreditsExhausted('Gemini credits are used up')
    return path


def scored_rows(records, run_config, prompt_source, results_dir, system_instruction, google_search, offsets):
    """Legacy and new scores side by side for one run (one row per record; parse failures kept, unscored)."""
    results = load_results(Path(results_dir) / f"{run_config['name']}.jsonl")
    rows = []
    for record in records:
        digest = prompt_hash(prompt_for(record, prompt_source), run_config['model'], system_instruction, google_search)
        result = results.get((record['employer_key'], digest))
        parsed = parse_answer(result.get('text')) if result and not result.get('error') else None
        new = shown_scores(parsed['raw_scores'], offsets) if parsed else {}
        row = {'run': run_config['name'], 'employer_key': record['employer_key'], 'name': record['name'],
               'answered': bool(result and not result.get('error')), 'parsed': parsed is not None,
               'error': (result or {}).get('error'), 'searches': (result or {}).get('searches'),
             'web_search_queries': (result or {}).get('web_search_queries'),
               'prompt_tokens': (result or {}).get('prompt_tokens'), 'output_tokens': (result or {}).get('output_tokens'),
               'thinking_tokens': (result or {}).get('thinking_tokens'), 'tool_tokens': (result or {}).get('tool_tokens'),
               'seconds': (result or {}).get('seconds'), 'cost': call_cost(result) if result else None}
        for metric in METRICS:
            row[f'legacy_{metric}'] = record['legacy']['scores'][metric]
            row[f'new_{metric}'] = new.get(metric)
            row[f'legacy_{metric}_summary'] = record['legacy']['summaries'][metric]
            row[f'new_{metric}_summary'] = parsed['summaries'][metric] if parsed else None
        rows.append(row)
    return rows
