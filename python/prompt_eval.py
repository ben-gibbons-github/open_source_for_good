"""Judging prompt variants (search_first_testing.ipynb): does each answer's wording follow the legal guidelines, and how
do its scores spread against the legacy ones. The judge is a Gemini call in JSON mode, cached by the summaries it read."""
import hashlib
import json
import re
import threading
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

import employer_ai as ea

JUDGE_SCHEMA = {
    'type': 'OBJECT',
    'properties': {
        'compliance': {'type': 'INTEGER'},
        'unattributed_allegations': {'type': 'INTEGER'},
        'inflammatory_statements': {'type': 'INTEGER'},
        'negative_findings': {'type': 'INTEGER'},
        'note': {'type': 'STRING'},
    },
    'required': ['compliance', 'unattributed_allegations', 'inflammatory_statements', 'negative_findings', 'note'],
}

JUDGE_PROMPT = """You review employer summaries on a public website for legal risk. The site's rules for these summaries:
1. Allegations, lawsuits, investigations and controversies are never stated as settled facts; they are attributed to a source
   ("According to public regulatory filings...", "Per news reports...", "alleged in pending civil suits").
2. Evaluations read as analytical syntheses in objective, descriptive language, not declarative or inflammatory accusations
   (write "Public reporting indicates high executive turnover", not "The company is run by toxic leadership").
3. Public data types are cited where they apply (SEC filings, job descriptions, Glassdoor/Blind review trends, news reporting).
4. Allegations are distinguished from proven facts.
Proven facts (a court judgment, a settled penalty, a filing) may be stated as facts with their source. Negative findings are allowed:
the rules govern wording, not whether to mention them.

Rate the three summaries below together.
- compliance: 1 (several clear breaches) to 5 (fully compliant).
- unattributed_allegations: allegations or controversies stated as fact without a source.
- inflammatory_statements: declarative or inflammatory accusations.
- negative_findings: distinct negative findings mentioned at all (attributed or not): how much bad news the summaries carry.
- note: one short sentence on the main issue, or "none".

AUDIT SUMMARY:
{audit}

IMPACT SUMMARY:
{impact}

QUALITY OF LIFE SUMMARY:
{qol}
"""


class Judge:
    def __init__(self, client, cache_path, model='gemini-3.8-flash'):
        self.client, self.model = client, model
        self.path = Path(cache_path)
        self.cache = {}
        if self.path.exists():
            for line in self.path.read_text().split('\n'):
                if line.strip():
                    row = json.loads(line)
                    self.cache[row['key']] = row['verdict']
        self.lock = threading.Lock()

    def verdict(self, summaries):
        key = hashlib.sha256(json.dumps([self.model, summaries], sort_keys=True).encode()).hexdigest()[:20]
        if key in self.cache:
            return self.cache[key]
        prompt = JUDGE_PROMPT.format(audit=summaries['audit'], impact=summaries['impact'], qol=summaries['qualityOfLife'])
        answer = ea.ask(self.client, self.model, prompt, 'You are a careful legal reviewer. Output JSON only.', google_search=False,
                        response_schema=JUDGE_SCHEMA)
        verdict = json.loads(answer['text'])
        with self.lock:
            self.cache[key] = verdict
            with self.path.open('a') as out:
                out.write(json.dumps({'key': key, 'verdict': verdict}) + '\n')
        return verdict


NEGATIVE_WORDS = re.compile(r'\b(fraud\w*|scam\w*|toxic|abus\w*|lawsuit\w*|violat\w*|layoff\w*|red flag\w*|ghost|illegitimate|unethical|exploit\w*|'
                            r'penalt\w*|fine[sd]?|settle\w*|investigat\w*|complaint\w*|burnout|turnover)\b', re.I)


def spread_metrics(legacy, new):
    """How new scores relate to legacy ones: slope (1 keeps the spread), std ratio, bias, Spearman rank agreement, MAE."""
    legacy, new = np.asarray(legacy, float), np.asarray(new, float)
    slope = float(np.polyfit(legacy, new, 1)[0]) if len(legacy) > 2 else float('nan')
    return {'slope': round(slope, 2), 'std ratio': round(float(new.std() / legacy.std()), 2), 'bias': round(float((new - legacy).mean()), 1),
            'rank rho': round(float(spearmanr(legacy, new)[0]), 2), 'MAE': round(float(np.abs(new - legacy).mean()), 1)}
