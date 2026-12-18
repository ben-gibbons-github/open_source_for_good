"""Review sub-ratings an answer can stand on (2026-10-07; experiments/2026-10-07_review_subratings_grounded.ipynb).

A Quality of Life sub-rating (work-life balance, pay and benefits, job security, management, culture, career) sets its
review level by code (scorecard REVIEW_BANDS), so it must be the review page's own rating for that category, stated in the
item the answer cites (`review_numbers_source`). On the published answers it often wasn't: of 2,498 sub-ratings cited to
Glassdoor pages, 832 weren't in the cited item at all and 315 stood elsewhere in it, often one review's own stars on a page
whose category averages need signing in ("Sign in to unlock all ratings"). This module clears a sub-rating its page
doesn't state, deterministically; the level it would have set is then the model's own reading of the reviews.

What counts as stated, by site:
- Glassdoor: inside the page's "Ratings by category" block, the value just before its category ("4.1 Work/Life balance").
  A single review's stars ("Current employee ... 1.0 Work/Life balance") never do.
- Indeed and the other review sites: the value next to its category, either way round ("Work-life balance 3.3",
  "3.3 out of 5 stars for Work-life balance").
The overall rating, the recommend share and CEO approval are left as they are: the pages show them without signing in.
"""
from __future__ import annotations

import json
import re

ON = False   # off until measured (the notebook above); experiments switch it on and off
SOURCE = 'review_numbers_source'
# Each sub-rating's category as the review sites name it.
CATEGORIES = {
    'rating_work_life_balance': r'work\s*[/-]?\s*life(?:\s+balance)?',
    'rating_pay_benefits': r'(?:compensation|pay|salary)(?:\s*(?:and|&|/)\s*benefits)?',
    'rating_job_security': r'job\s+security(?:\s*(?:and|&)\s*advancement)?',
    'rating_management': r'(?:senior\s+)?management',
    'rating_culture': r'(?:company\s+)?culture(?:\s*(?:and|&)\s*values)?',
    'rating_career': r'career(?:\s+opportunities|\s+growth)?',
}
CATEGORY_BLOCK = re.compile(r'Ratings by category', re.I)
BLOCK_CHARS = 400   # Glassdoor's block: six or seven "4.1 Category" pairs


def value_pattern(value):
    """A rating as pages print it: 4 is "4" or "4.0", 3.6 is "3.6"."""
    number = float(value)
    if number == int(number):
        return rf'(?<![\d.]){int(number)}(?:\.0)?(?![\d])'
    return rf'(?<![\d.]){number:.1f}(?![\d])'


def stated(text, key, value, site):
    """Whether the item's text states this sub-rating as the page's own rating for its category."""
    import evidence_meta
    text = evidence_meta.plain_numbers(text)
    category, number = CATEGORIES[key], value_pattern(value)
    if site == 'glassdoor':
        block = CATEGORY_BLOCK.search(text)
        if not block:
            return False
        window = text[block.end():block.end() + BLOCK_CHARS]
        return re.search(rf'{number}\s*★?\s*{category}', window, re.I) is not None
    return re.search(rf'{category}\s*:?\s*{number}|{number}\s*(?:out of 5 stars for\s*|★\s*)?{category}', text, re.I) is not None


def site_of(domain):
    domain = (domain or '').lower()
    return 'glassdoor' if 'glassdoor' in domain else 'indeed' if 'indeed' in domain else 'other'


def ungrounded(quality_of_life, items):
    """[(key, value, item number)]: the sub-ratings in a Quality of Life part that their cited item doesn't state.
    items: claim_check.evidence_items ({n: {'domain', 'text', ...}})."""
    n = quality_of_life.get(SOURCE)
    item = items.get(n) if isinstance(n, int) else None
    text = (item or {}).get('text', '')
    out = []
    for key in CATEGORIES:
        value = quality_of_life.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not text or not stated(text, key, value, site_of((item or {}).get('domain'))):
                out.append((key, value, n))
    return out


def apply(answer_text, prompt):
    """The answer with the sub-ratings its cited review page doesn't state cleared: (answer text, [{'question', 'from',
    'to', 'n', 'kind'}]). completeness.apply runs it first, wherever an answer is published."""
    if not ON:
        return answer_text, []
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, []
    part = (answer.get('rubric') or {}).get('qualityOfLife') if isinstance(answer.get('rubric'), dict) else None
    if not isinstance(part, dict):
        return answer_text, []
    import claim_check
    cleared = ungrounded(part, claim_check.evidence_items(prompt))
    if not cleared:
        return answer_text, []
    for key, _, _ in cleared:
        part[key] = None
    return json.dumps(answer, ensure_ascii=False), [{'question': key, 'from': value, 'to': None, 'n': n,
                                                     'kind': 'sub-rating its review page does not state'} for key, value, n in cleared]
