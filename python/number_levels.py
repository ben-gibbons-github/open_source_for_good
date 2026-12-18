"""Numbers first (the owner, 2026-10-20: "small bug I noticed with tesla QOL: the numbers don't quite line up with the cited
facts. We should have those numbers hard coded into the medals matrix & then the medal is derived from the number").

Every level that rests on a number is derived here from that number, by fixed bands: the answer stores the number, code
derives the level, and the tray shows the number beside its band, so a level can never disagree with its cited figure.
python/medal_steps.py (9.90.0's climate and nature ladders) is the model; this module covers the rest, and holds the
review pages' readers that say which numbers an item states.

The bands, and where each is set (one place each; nothing here invents a band):
    overall_sentiment   from review_rating (out of 5), weighed for its reviews (scorecard.weighted_rating) and, since
                        9.92.0, rounded to one decimal before the band is read: 4.2+ very_positive, 3.6-4.1 positive,
                        3.0-3.5 mixed, 2.4-2.9 negative, under 2.4 very_negative (scorecard.json sentimentBands)
    work_life_balance   from rating_work_life_balance: 4.0+ sustainable, 3.0-3.9 busy, under 3.0 heavy; burnout and a
                        short week are facts no rating shows, kept as given (scorecard.json reviewBands)
    treatment           from the mean of rating_management and rating_culture: 3.6+ respectful, 3.0-3.5 mixed, under 3.0
                        poor; hostile and harassment kept as given, very_respectful kept in the top band (reviewBands)
    career_growth       from rating_career: 4.0+ strong, 3.0-3.9 some, under 3.0 limited; exceptional investment kept,
                        very_strong kept in the top band (reviewBands)
    compensation        from this site's pay measure, its job ads' median posted pay against market pay: 50%+ above
                        way_above_market, 20% to 49% above above_market, 15% below to 19% above at_market, more than 15%
                        below below_market (pay_level.LEVELS; the measure counts only a level 80% of resamples agree on)
    organisation_size   from a staff count: 1,000+ large, 100-999 medium, 10-99 small, under 10 micro (own_data.SIZE_BANDS)
    reach               from the people helped a year: 100 Bronze, 1,000 Silver, 10,000 Gold, 100,000 Platinum, 1,000,000
                        Titanium (hand_score.REACH_FLOORS)
    climate_solutions,  a year's figure on its column's ladder, own reports one full level below (medal_steps.level_for)
    nature_protected
    philanthropy        a year's giving: Silver $1M, Gold $5M, Platinum $10M, Titanium $100M, money raised or routed at a
                        tenth (hand_score.giving_reading)
    legal_severity,     a settlement's or penalty's amount: $1M+ serious, $100,000+ moderate; enforcement significant from
    regulatory_enf.     $100,000 (hand_score.legal_amount_warning)
Numbers with no level of their own (shown as numbers, scored by the layer's rows): recommend_pct, ceo_approval_pct,
rating_pay_benefits, rating_job_security, and review_rating itself.

    python3 python/number_levels.py export     # writes server/src/searching/scorecard/number_bands.json (the tray's copy)
    python3 python/number_levels.py check      # the server copy matches
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCORECARD_FILE = ROOT / 'server' / 'prompts' / 'company_ai_v8' / 'scorecard.json'
SERVER_COPY = ROOT / 'server' / 'src' / 'searching' / 'scorecard' / 'number_bands.json'

_live = None


def live():
    """The live scorecard's bands (sentimentBands, reviewBands, reviewEvidence), read once."""
    global _live
    if _live is None:
        _live = json.loads(SCORECARD_FILE.read_text())
    return _live


# ── Review ratings ────────────────────────────────────────────────────────────────────────────────
SUB_RATINGS = ('rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security', 'rating_management', 'rating_culture',
               'rating_career')
ALIASES = {'review_rating': 'rate', 'rating_work_life_balance': 'wlbr', 'rating_pay_benefits': 'payr', 'rating_job_security': 'secr',
           'rating_management': 'mgmtr', 'rating_culture': 'cultr', 'rating_career': 'carr', 'recommend_pct': 'rec',
           'ceo_approval_pct': 'ceo'}
WORDS = {'review_rating': 'overall', 'rating_work_life_balance': 'work-life balance', 'rating_pay_benefits': 'pay and benefits',
         'rating_job_security': 'job security', 'rating_management': 'management', 'rating_culture': 'culture',
         'rating_career': 'career', 'recommend_pct': 'would recommend it', 'ceo_approval_pct': 'approve of its chief executive'}


def rating_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= 5


def sentiment_for(rating, reviews=None):
    """overall_sentiment's level for a rating out of 5: weighed toward the ordinary rating for its reviews (n / (n + 5)),
    rounded to one decimal, then banded. None without a rating. `reviews` None: the rating as stated (the hand answer's
    band, which `add` checks)."""
    if not rating_number(rating):
        return None
    value = float(rating)
    ev = live().get('reviewEvidence')
    if reviews is not None and ev:
        value = ev['prior'] + reviews / (reviews + ev['prior_reviews']) * (value - ev['prior'])
    value = round(value * 10 + 1e-6) / 10   # scorecard.banded_rating: at one decimal, as ratings are printed
    return next(band['level'] for band in live()['sentimentBands'] if value >= band['atLeast'] - 1e-9)


def review_band(question, values):
    """(level, mean) a banded review level takes from its sub-ratings ({rating key: value}), else (None, None)."""
    for key, ratings, bands, _kept, _kept_top in live().get('reviewBands', []):
        if key != question:
            continue
        got = [values.get(r) for r in ratings if rating_number(values.get(r))]
        if not got:
            return None, None
        mean = sum(got) / len(got)
        return next(name for bound, name in bands if mean >= bound - 1e-9), mean
    return None, None


def review_band_kept(question, given, level):
    """Whether a given level stands whatever the rating (a fact no rating shows; a standout in the top band)."""
    for key, _ratings, bands, kept, kept_top in live().get('reviewBands', []):
        if key == question:
            return given in kept or (given in kept_top and level == bands[0][1])
    return False


# 9.94.0: treatment's order, worst last: a level cited to a matter (not the review page) worse than the band stands
# (scorecard.FINDING_FLOORS, scoringGuide 10.41).
TREATMENT_ORDER = ('very_respectful', 'respectful', 'mixed', 'poor', 'hostile', 'harassment_or_discrimination')

BANDED = {key: ratings for key, ratings, *_ in live().get('reviewBands', [])} if SCORECARD_FILE.exists() else {}


def band_text(question, level):
    """The band's range in words: 'positive: 3.6 to 4.1 out of 5'."""
    if question == 'overall_sentiment':
        bands = [(b['atLeast'], b['level']) for b in live()['sentimentBands']]
    else:
        bands = next(([tuple(b) for b in bs] for key, _r, bs, *_ in live().get('reviewBands', []) if key == question), [])
    for i, (bound, name) in enumerate(bands):
        if name != level:
            continue
        top = bands[i - 1][0] if i > 0 else None
        if top is None:
            return f'{level.replace("_", " ")}: {bound:.1f} or more out of 5'
        if bound <= 0:
            return f'{level.replace("_", " ")}: under {top:.1f} out of 5'
        return f'{level.replace("_", " ")}: {bound:.1f} to {top - 0.1:.1f} out of 5'
    return level.replace('_', ' ')


# ── Pay against the market (this site's measure) ───────────────────────────────────────────────────
def pay_bands():
    import pay_level
    return [(bound, level) for bound, level in pay_level.LEVELS]


def pay_level_for(percent):
    """compensation's level for a median posted pay `percent` above (+) or below (-) the market (pay_level.LEVELS)."""
    ratio = 1 + percent / 100
    return next(level for bound, level in pay_bands() if ratio >= bound - 1e-9)


def pay_band_text(level):
    """'at market: from 15% below to 19% above market pay'."""
    bands = pay_bands()
    words = {'way_above_market': 'well above market', 'above_market': 'above market', 'at_market': 'at market',
             'below_market': 'below market'}
    for i, (bound, name) in enumerate(bands):
        if name != level:
            continue
        top = bands[i - 1][0] if i > 0 else None
        def pct(r):
            p = round((r - 1) * 100)
            return f'{abs(p)}% {"above" if p > 0 else "below"}' if p else 'market pay'
        if top is None:
            return f'{words[level]}: {pct(bound)} market pay or more'
        if bound <= 0:
            return f'{words[level]}: more than {pct(top).split()[0]} below market pay'
        return f'{words[level]}: from {pct(bound)} to {round((top - 1) * 100) - 1}% above market pay'
    return level.replace('_', ' ')


PAY_ITEM = re.compile(r'the median ad pays (?:the same as|(\d+)% (above|below)) the market pay', re.I)


def pay_percent_stated(text):
    """The percent above (+) or below (-) the market that a pay-data item states, else None."""
    m = PAY_ITEM.search(text or '')
    if not m:
        return None
    return 0 if not m.group(1) else int(m.group(1)) * (1 if m.group(2).lower() == 'above' else -1)


def pay_words(percent):
    return 'the same as market pay' if percent == 0 else f'{abs(percent)}% {"above" if percent > 0 else "below"} market pay'


# ── Size and Reach ─────────────────────────────────────────────────────────────────────────────────
def size_for(staff):
    import own_data
    return own_data.size_level(int(staff)) if staff and staff > 0 else None


SIZE_TEXT = {'large_1000_plus': 'large: 1,000 staff or more', 'medium_100_to_999': 'medium: 100 to 999 staff',
             'small_10_to_99': 'small: 10 to 99 staff', 'micro_under_10': 'micro: under 10 staff'}
REACH_FLOORS = (('titanium', 1_000_000), ('platinum', 100_000), ('gold', 10_000), ('silver', 1_000), ('bronze', 100))


def reach_for(people):
    """Reach's level for that many people a year, None under 100."""
    return next((level for level, floor in REACH_FLOORS if people >= floor), None)


# ── What a review page states ──────────────────────────────────────────────────────────────────────
_N = r'([1-5](?:[.,]\d)?)'
# Glassdoor prints each category's rating BEFORE its label ("4.1 Work/Life balance"); Indeed and most others print the label
# first ("Work-life balance 3.3", "3.3 out of 5 stars for Work-life balance").
GLASSDOOR_LABELS = [
    (re.compile(r'culture\s*(?:&|and)\s*values', re.I), 'rating_culture'),
    (re.compile(r'work\s*/\s*life\s*balance', re.I), 'rating_work_life_balance'),
    (re.compile(r'career\s*opportunities', re.I), 'rating_career'),
    (re.compile(r'senior\s*management', re.I), 'rating_management'),
    (re.compile(r'compensation\s*(?:&|and)\s*benefits', re.I), 'rating_pay_benefits'),
    (re.compile(r'(?:equality\s*,\s*)?diversity(?:\s*,\s*equity)?\s*(?:&|and)\s*inclusion', re.I), None),
]
INDEED_LABELS = [
    (r'work\s*(?:[- ]|&|and)\s*life\s+balance', 'rating_work_life_balance'),
    (r'(?:pay|compensation)\s*(?:&|and)\s*benefits', 'rating_pay_benefits'),   # 9.107.1: "4.4 Compensation & Benefits"
    (r'job security\s*(?:&|and)\s*advancement', 'rating_job_security'),
    (r'management', 'rating_management'),
    (r'culture', 'rating_culture'),
]


def _float(text):
    return float(text.replace(',', '.'))


# 9.116.3 (review lead 6): the block as a page's markdown prints it, each entry a link to the reviews filtered by its category
# ("### Ratings by category [3.7 Work/Life balance](https://www.glassdoor.co.uk/Reviews/...?filter.searchCategory=...)
# [3.6 Culture and values](...)"): read as the plain block is (UCAN's and Aberdeenshire Council's pages on glassdoor.com.hk,
# .co.uk, .ie and .sg had given no category). A cut link (the snippet ends inside it) ends the block after its entry. A single
# review's own category stars (a review card: "* 3.0 3.0 Work/Life balance ... Pros") are not the block and stay unread.
GLASSDOOR_ENTRY = re.compile(r'\s*\[?\s*([1-5]\.\d)\s*★?\s*')
GLASSDOOR_LINK_END = re.compile(r'\]\([^)\s]*\)')
GLASSDOOR_CATEGORY_LINK = re.compile(r'\[\s*([1-5]\.\d)\s*★?\s*([A-Za-z/&, ]{4,60}?)\s*\]\(https?://[^)\s]*[?&]filter\.searchCategory=[A-Z_]+\)')


def glassdoor_categories(text):
    """{rating key: value} from Glassdoor's "Ratings by category" block (each number before its label, plain or as markdown
    links); {} without it."""
    at = text.find('Ratings by category')
    if at < 0:
        return {}
    pos, out = at + len('Ratings by category'), {}
    while True:
        m = GLASSDOOR_ENTRY.match(text, pos)
        if not m:
            break
        for rx, key in GLASSDOOR_LABELS:
            lm = rx.match(text, m.end())
            if lm:
                if key:
                    out.setdefault(key, float(m.group(1)))
                pos = lm.end()
                if m.group(0).lstrip().startswith('['):
                    link = GLASSDOOR_LINK_END.match(text, pos)
                    if not link:
                        return out
                    pos = link.end()
                break
        else:
            break
    # The block's links elsewhere on a page cut into pieces ("... CULTURE) [4.0 Work/Life balance](https://www.glassdoor.ie/
    # Reviews/...?filter.searchCategory=WORK_LIFE_BALANCE) ..."): only the block links a rating to its category's filter.
    for m in GLASSDOOR_CATEGORY_LINK.finditer(text, at):
        for rx, key in GLASSDOOR_LABELS:
            if key and rx.fullmatch(m.group(2).strip()):
                out.setdefault(key, float(m.group(1)))
    return out


def indeed_categories(text):
    """{rating key: value} from Indeed's "Detailed ratings" block ("1. Work-life balance 3.7 3.7 out of 5 stars for ..."), or
    its number-first block ("Explore reviews by category 4.7 Work & Life Balance 4.4 Compensation & Benefits ...": 9.107.1,
    review lead 4's tool note; the block had no "Detailed ratings" heading, so `add` and subcheck22.py read nothing)."""
    at = re.search(r'Detailed ratings|reviews by category', text, re.I)
    if not at:
        return {}
    window = text[at.end():at.end() + 700].replace('\\.', '.')   # some pages escape the point ("2\.9")
    out = {}
    for label, key in INDEED_LABELS:
        # Indeed prints every category rating with one decimal, twice: "Work-life balance 2.9 2.9 out of 5 stars for ...".
        m = re.search(rf'(?:\d\.\s*)?{label}\s+([1-5][.,]\d)\s+\1\s+out of 5 stars for', window, re.I) or \
            re.search(rf'([1-5][.,]\d) out of 5 stars for {label}', window, re.I) or \
            re.search(rf'(?<![\d.])([1-5][.,]\d)\s*★?\s+{label}\b', window, re.I)   # number first: "3.5 Work & Life Balance" (2026-10-21)
        if m:
            out[key] = _float(m.group(1))
    return out


GLASSDOOR_RATING = [re.compile(r'has an employee rating of ([1-5]\.\d) out of 5 stars', re.I),
                    re.compile(r'\bReviews?\s+([1-5]\.\d)\s+\d{1,3}% would recommend', re.I),
                    re.compile(r'\bSnapshot\s+([1-5]\.\d)\s+based on', re.I),
                    re.compile(r'\breviews\s+([1-5]\.\d)\s+\d{1,3}% would recommend', re.I)]
INDEED_RATING = [re.compile(r'Overall rating\s+([1-5]\.\d)\s+Based on', re.I)]
RECOMMEND = re.compile(r'(\d{1,3})\s?% would recommend(?: it)? to a friend', re.I)
CEO = re.compile(r'(\d{1,3})\s?% approve of (?:the )?CEO', re.I)


def stated_numbers(text, domain):
    """The review numbers an employee review page's text states as the page's own: {key: value} for review_rating,
    the sub-ratings, recommend_pct and ceo_approval_pct (English Glassdoor and Indeed pages; other sites and languages
    give {} for what they don't print in these words), and 'reviews' (evidence_meta.review_count)."""
    import evidence_meta
    text, host = evidence_meta.plain_numbers(text or ''), (domain or '').lower()
    out = {}
    if 'glassdoor' in host:
        for rx in GLASSDOOR_RATING:
            m = rx.search(text)
            if m:
                out['review_rating'] = float(m.group(1))
                break
        out.update(glassdoor_categories(text))
        m = RECOMMEND.search(text)
        if m and 0 <= int(m.group(1)) <= 100:
            out['recommend_pct'] = int(m.group(1))
        m = CEO.search(text)
        if m and 0 <= int(m.group(1)) <= 100:
            out['ceo_approval_pct'] = int(m.group(1))
    elif 'indeed' in host:
        for rx in INDEED_RATING:
            m = rx.search(text)
            if m:
                out['review_rating'] = float(m.group(1))
                break
        out.update(indeed_categories(text))
    count = evidence_meta.review_count(text)
    if count:
        out['reviews'] = count
    return out


# A review page narrowed to a job family, topic, word, title or place (Indeed's fjobcat=, ftopic=, ftext=, floc=; Glassdoor's
# city, metro and state pages) never gives a category rating; a country page does (scoringGuide 1).
NARROW_URL = re.compile(r'/locations/|_DEPT\d|[?&]f(?:jobcat|topic|text|loc|title|jobtitle)\b|[?&]filter\.|_I[CMS]\d|_IL\.(?!.*_IN\d)', re.I)


def narrow_page(url):
    return bool(NARROW_URL.search(url or ''))


TITLE_COMPANY = [re.compile(r'^(?:Working at )?(.+?)(?: Reviews| Employee Reviews|: [\d,]+ (?:\w+ )?Reviews|: Employee Reviews| \||$)', re.I)]
_LEGAL = re.compile(r'\b(?:inc|llc|ltd|limited|plc|corp|corporation|company|co|group|the|gmbh|sa|ag|nv|bv)\b\.?', re.I)


def _plain(name):
    return ' '.join(_LEGAL.sub(' ', re.sub(r'[^\w&]+', ' ', (name or '').lower())).split())


def title_company(text):
    """The company a review page is titled for ("CSL Plasma Reviews: ..." -> "CSL Plasma")."""
    head = (text or '').split(' — ')[0]
    m = TITLE_COMPANY[0].search(head)
    return m.group(1).strip() if m else ''


def same_employer_page(text, names):
    """Whether a second review page is titled for the employer: its title's company is the employer's name or the overall
    page's, legal suffixes aside. A subsidiary's page ("CSL Plasma", "Part of CSL"; Pall, "Part of Danaher") or a namesake's
    ("Riverside Health services" for Riverside Health) is not; a page titled another way for the same employer ("Inova" for
    Inova Health) is left out too: its category ratings are then not asked for."""
    titled = _plain(title_company(text))
    return bool(titled) and any(titled == _plain(n) for n in names if n)


# ── The tray's words ───────────────────────────────────────────────────────────────────────────────
def rating_fact(value, reviews=None, domain=''):
    """'3.6 out of 5 on glassdoor.com, 12,192 reviews'."""
    site = f' on {domain}' if domain else ''
    count = f', {reviews:,} reviews' if reviews else ''
    return f'{value:g} out of 5{site}{count}'


# ── The server's copy ──────────────────────────────────────────────────────────────────────────────
def exported():
    """The bands the tray needs that the live scorecard doesn't hold (the others it reads from scorecard.json)."""
    import pay_level
    return {
        'about': 'Written by python/number_levels.py export (9.92.0, numbers first): the bands that turn a stored number into its '
                 'level, for the tray\'s number facts (NumberFacts.ts). The review bands are scorecard.json\'s own '
                 '(sentimentBands, reviewBands). Never edit by hand.',
        'pay': {'bands': [[bound, level] for bound, level in pay_level.LEVELS], 'section': pay_level.SECTION,
                'statedPattern': PAY_ITEM.pattern},
        'size': {'bands': [[bound, level] for bound, level in __import__('own_data').SIZE_BANDS], 'words': SIZE_TEXT},
        'reach': {'floors': [[level, floor] for level, floor in REACH_FLOORS]},
        'subRatings': list(SUB_RATINGS),
    }


def main(argv):
    sys.path.insert(0, str(HERE))
    if argv[:1] == ['export']:
        SERVER_COPY.write_text(json.dumps(exported(), indent=1) + '\n')
        print(f'wrote {SERVER_COPY}')
    elif argv[:1] == ['check']:
        same = SERVER_COPY.exists() and json.loads(SERVER_COPY.read_text()) == json.loads(json.dumps(exported()))
        print('number_bands.json matches' if same else 'number_bands.json differs: run `python3 python/number_levels.py export`')
        sys.exit(0 if same else 1)
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
