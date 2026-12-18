"""Mechanical claim checks for a hand answer's summaries and its staff line (coordinator, 2026-10-26: the spot check of hand
answers published at add found 37.5% of 120 wrong; agent/questions/2026-10-26-spot-published.md). hand_score.build runs
these, so `add`, `update` and `update-check` refuse the same answers and say why, in words the writer can act on.

(a) every number in a summary sentence (digits with separators, %, ordinals, years, money, "1.7 million") must appear in the
    text of an item that sentence cites. Written numbers in the items count ("eight states" is 8); a figure the sentence
    rounds to its own precision ("1.7 million" for 1,770,000, "about 72,000" for 72,512) counts; a year within one year of
    an cited item's own date counts ("last year" in a 2024 article is 2023); dotted or dashed identifiers (0479.339.560,
    2025-26) are not figures.
(b) no quoted wording of five words or more in a summary: summaries are in our own words, never quotes (the ethics rule).
    A quoted title that a cited item gives word for word (every word capitalised) is a name, not wording, and passes.
(c) `--staff N` (the size line's staff figure) must be stated in the item the size line cites, as N, or in a range or '+'
    figure that contains N; beside it (in its clause) that item must say employees; a figure beside providers, members,
    volunteers or personnel is refused.

Pure functions: the compact's parsed fields and summaries, the evidence items (claim_check.evidence_items) and the staff
figure go in; message lines come out. No database, no network.
"""
import math
import re

import evidence_meta   # plain_numbers: Markdown-escaped decimals and commas ("3\\.4", "1\\,234") read as plain numbers
import number_levels as nl   # narrow_page: the review pages a rating is never read from (search, filtered, place pages)

WORD_NUMBERS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16, 'seventeen': 17,
                'eighteen': 18, 'nineteen': 19, 'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60,
                'seventy': 70, 'eighty': 80, 'ninety': 90, 'hundred': 100}
SCALES = {'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'million': 1e6, 'mn': 1e6, 'mio': 1e6, 'm': 1e6, 'thousand': 1e3, 'k': 1e3}
# A number token: digits (comma or dot groups, or a plain run with an optional decimal part), an optional money sign, an
# optional % or "percent", and an optional scale word. Not inside an identifier: no digit, '.', ',' or '-' before it, and
# no '.', '-' or '/' then a digit after it (0479.339.560, 2025-26).
NUMBER = re.compile(r'(?<![\w.,])(?<!\d[.\-/])(?:US\$|A\$|C\$|NZ\$|\$|£|€)?'
                    r'(\d{1,3}(?:[,  ]\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?!\d)|\d+(?:\.\d+|,\d{1,2}(?!\d))?)(?!\d)(?![.\-/]\d)'
                    r'(?![(]\w[)])(?:\s?%|\s?(?:per ?cent|percent)\b)?(?:[\s-]?(billion|million|thousand|bn|mn|mio|k|m|b)(?!\w))?', re.I)
# 2026-10-27 (rr-lane51, Åmål): no partial number either ((?!\d) after the digits): "16-30" had read as the figure 1 and "2025-26"
# as 202, in the items and the summaries, so "aged 16 to 30" was refused against an item that says "ages of 16-30"; RANGE reads a
# range's two ends.
ISO_YEAR = re.compile(r'\b((?:19|20)\d\d)-\d{2}-\d{2}\b')   # 2026-01-25: its year is a figure, its dashes are not an identifier
WORD_NUMBER = re.compile(r'\b(' + '|'.join(sorted(WORD_NUMBERS, key=len, reverse=True)) + r')\b', re.I)
CITATION = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
RANGE = re.compile(r'(\d{1,3}(?:[,.]\d{3})+|\d+)\s*(?:-|–|—|to|à)\s*(\d{1,3}(?:[,.]\d{3})+|\d+)(?![\d%])')
PLUS = re.compile(r'(\d{1,3}(?:[,.]\d{3})+|\d+)\s*\+')
ABBREV_END = re.compile(r'(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Dr|Mr|Mrs|Ms|Jr|Sr|vs|approx|Mt|Nos?|e\.g|i\.e|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)|\b[A-Z])\.$')   # months: rr-lane104, Keiser's "Aug."
QUOTE = re.compile(r'[“"]([^“”"\n]{1,400})[”"]')
QUOTE_WORDS = 5
OUT_OF = re.compile(r'out of\s*$', re.I)
# A figure beside which an item says it counts providers, members, volunteers or personnel is not a staff count.
NOT_EMPLOYEES = re.compile(r'\b(providers?|members?|volunteers?|personnel)\b', re.I)
# 1.7.1 (2026-10-27, the pilot's nextep hr: "80 collaborateurs" was refused as not employees): the employee words of the other languages
# the evidence is written in. ONE list, shared by the staff check (EMPLOYEE_WORDS) and the reader of a headcount (EMPLOYEE_NOUN).
# 'salariés', not 'salari': an English "6 salaries" is not a headcount (the hold reader's test, 2026-10-27)
EMPLOYEE_STEMS = ('Mitarbeit', 'Beschäftig', 'salariés', 'salariées', 'salarié', 'employé', 'collaborateur', 'werknemer', 'medewerk',
                  'empleado', 'trabajador', 'dipendent', 'funcionári', 'colaborador', 'medarbejder', 'ansatt', 'anställd', 'pracowni',
                  'työntekij', 'medarbetar', 'anställda', 'werkenden', 'personeel', 'medarbeider')   # 2026-10-27: Swedish medarbetare (Åmåls kommun), Dutch
EMPLOYEE_WORDS = re.compile(r'employ|staff|workforce|workers?\b|colleagues?|headcount|team members?|company size|company of|associates|'
                            r'\bFTE|' + '|'.join(EMPLOYEE_STEMS) + r'|\bjobs?\b', re.I)
CLAUSE_END = re.compile(r'[,;.|*\n]')
WINDOW = 60   # characters either side of a staff figure, cut at the nearest clause break


def _groups_out(digits):
    """The numbers a separated digit token can mean: thousands with ',' groups, thousands or a decimal with '.' groups."""
    raw = digits.replace(' ', '').replace(' ', '')
    out = set()
    if re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?', raw):   # 28,308 and 28,308.00 (money)
        out.add(float(raw.replace(',', '')))
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', raw):
        out.add(float(raw.replace('.', '')))
    if re.fullmatch(r'\d+(?:\.\d+)?', raw):
        out.add(float(raw))
    if re.fullmatch(r'\d+,\d{1,2}', raw):   # a German or French decimal comma: 16,6%, 32,4 Mrd.
        out.add(float(raw.replace(',', '.')))
    return out


def _value(digits, scale=''):
    mult = SCALES.get((scale or '').lower(), 1)
    return {v * mult for v in _groups_out(digits)}


DATE = re.compile(r'(?<![\d.,/-])(\d{1,2})[/.-](\d{1,2})[/.-]((?:19|20)\d\d|\d{2})(?![\d/-])')   # 01/31/1997, 31.01.97


def _plain(text):
    """The text with Markdown escapes removed and every date split into its day, month and year (2026-10-26: a date was no
    figure, so its numbers were never checked; "01/31/1997" reads as 1, 31 and 1997 wherever it is written)."""
    return DATE.sub(lambda m: f' {m.group(1)} {m.group(2)} {m.group(3)} ', evidence_meta.plain_numbers(text or ''))


def figures(text, dates=()):
    """The numbers a text states, as values: digits (every reading of a separated figure), scaled figures and written numbers."""
    values = set()
    for piece in [_plain(text)] + [_plain(d) for d in dates]:
        values |= {float(y) for y in ISO_YEAR.findall(piece)}
        for m in NUMBER.finditer(piece):
            values |= _value(m.group(1), m.group(2))
        for m in RANGE.finditer(piece):   # "16-30", "ages 16 to 30": both ends are stated
            values |= _value(m.group(1), '') | _value(m.group(2), '')
        for m in WORD_NUMBER.finditer(piece):
            values.add(float(WORD_NUMBERS[m.group(1).lower()]))
    return values


def _years(dates):
    return {int(y) for d in dates for y in re.findall(r'\b((?:19|20)\d\d)\b', d or '')}


def _sig(digits, scale=''):
    """Significant figures a token is written to (a trailing-zero integer rounds: 72,000 is 2)."""
    plain = digits.replace(',', '').replace(' ', '').replace(' ', '')
    if '.' in plain and not re.fullmatch(r'\d{1,3}(?:\.\d{3})+', digits):
        return len(plain.replace('.', '').lstrip('0')) or 1
    if scale:
        return len(plain.rstrip('0')) or 1
    return len(plain.replace('.', '').rstrip('0')) or 1


def tokens(sentence):
    """(values, approximate, sig, digits) for each number token of a sentence. Approximate: the sentence may round it (a
    scale word, a decimal of at most two figures, or a trailing-zero integer such as 72,000; a year is never rounded)."""
    out = []
    sentence = _plain(sentence)
    for m in NUMBER.finditer(sentence):
        if OUT_OF.search(sentence[max(0, m.start() - 9): m.start()]):
            continue   # "3.9 out of 5": the scale of a rating, not a claim
        digits, scale = m.group(1), m.group(2) or ''
        plain = digits.replace(',', '').replace('.', '').replace(' ', '').replace(' ', '')
        is_year = bool(re.fullmatch(r'(?:19|20)\d\d', plain)) and not scale and not re.search(r'[,.]', digits)
        decimal = bool(re.search(r'\.\d', digits)) and not re.fullmatch(r'\d{1,3}(?:\.\d{3})+', digits)
        sig = _sig(digits, scale)
        approx = bool(scale) or (decimal and sig <= 2) or (not decimal and not is_year and sig >= 2 and sig < len(plain))
        out.append((_value(digits, scale), approx, sig, digits, is_year))
    # A summary's "16-30" claims both ends (NUMBER reads neither); a year span ("2025-26", "2019-2021") is the item's to state as a year.
    for m in RANGE.finditer(sentence):
        a, b = m.group(1), m.group(2)
        if '-' not in sentence[m.start():m.end()] or re.fullmatch(r'(?:19|20)\d\d', a.replace(',', '')):
            continue   # "16 to 30" is read by NUMBER already
        for digits in (a, b):
            out.append((_value(digits, ''), False, _sig(digits), digits, False))
    return out


def _close(a, b):
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def _rounded(x, sig):
    """x rounded, and truncated, to `sig` significant figures."""
    if x == 0:
        return {0.0}
    p = 10 ** (math.floor(math.log10(abs(x))) - sig + 1)
    return {round(x / p) * p, math.floor(x / p) * p}


def _stated(values, approx, sig, is_year, pool, years):
    if is_year and any(abs(y - int(v)) <= 1 for v in values for y in years):
        return True
    for v in values:
        if any(_close(v, x) for x in pool):
            return True
        if approx and any(_close(v, r) for x in pool for r in _rounded(x, sig)):
            return True
    return False


def sentences(text):
    # 2026-10-27 (rr-lane81, Prysmian: "6 of the 37 job ads ... post pay [73]." merged into the sentence before it): a sentence may start
    # with a figure too; a decimal or "No. 5" is not split (no space after the point, or ABBREV_END)
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z0-9"“(\[])', (text or '').strip())
    out = []
    for part in parts:
        if out and ABBREV_END.search(out[-1]):
            out[-1] += ' ' + part
        else:
            out.append(part)
    return [s for s in out if s.strip()]


def cited_items(sentence):
    nums = set()
    for group in CITATION.findall(sentence):
        nums |= {int(x) for x in re.findall(r'\d+', group)}
    return nums


def _title_in_cited(quoted, items, cited):
    """A quoted title: every word capitalised, and the cited items give it word for word (a job title, a programme's name)."""
    words = quoted.split()
    if not all(w[:1].isupper() or not w[:1].isalpha() for w in words):
        return False
    return any(quoted.lower() in (items.get(n, {}).get('text') or '').lower() for n in cited)


def summary_problems(name, text, items):
    """(a) and (b) for one summary (`name`: audit, impact or qol). `items`: {n: {'text', 'date'}}, the evidence."""
    problems = []
    for sentence in sentences(text):
        cited = cited_items(sentence)
        if not cited:
            continue   # an uncited sentence is refused by build's own check
        pool, years = set(), set()
        for n in cited:
            if n in items:
                pool |= figures(items[n].get('text') or '', dates=[items[n].get('date') or ''])
                years |= _years([items[n].get('date') or ''])
                years |= {int(y) for y in ISO_YEAR.findall(_plain(items[n].get('text') or ''))}
        for values, approx, sig, digits, is_year in tokens(CITATION.sub(' ', sentence)):
            if values and not _stated(values, approx, sig, is_year, pool, years):
                problems.append(f'{name} summary: "{sentence[:90]}" gives {digits}, which the items it cites '
                                f'({", ".join(f"[{n}]" for n in sorted(cited))}) do not state: cite the item that states it, or drop the figure')
                break
    for m in QUOTE.finditer(text or ''):
        words = len(m.group(1).split())
        if words >= QUOTE_WORDS and not _title_in_cited(m.group(1), items, cited_items(text)):
            problems.append(f'{name} summary quotes {words} words ("{m.group(1)[:60]}"): summarise in your own words, never quote a source (the ethics rule)')
    return problems


def _size_items(fields):
    """The items the size line cites (size=LEVEL@ITEM in the audit lines)."""
    return sorted({int(n) for line in fields.get('audit', []) for n in re.findall(r'\bsize=[a-z_0-9]+@(\d+)', line)})


def _fte_close(v, staff, digits):
    """A decimal headcount (an FTE: "1,183.5 FTE") states the staff figure it rounds to or truncates to (2026-10-26, review
    lead 13). Only comma-grouped or one-or-two-decimal figures count, so "1.183" (a dotted thousands) is not 1.183."""
    if v == int(v) or not re.fullmatch(r'\d{1,3}(?:,\d{3})+\.\d+|\d+[.,]\d{1,2}', digits):
        return False
    return staff - 0.5 <= v < staff + 1


def _figure_spans(text, staff):
    """(start, end, is_band) of each figure in text that is `staff`, or a range or '+' figure containing it. Markdown bold
    ("**59**") is removed first: its asterisks would end the clause the figure is read in (2026-10-26, review lead 13)."""
    spans = []
    text = _plain(re.sub(r'\*\*|__', '', text or ''))
    # 2026-10-28 (rr-lane112/114: Lund's "11 000 medarbetare", Oslo's "50 000 ansatte"): thousands grouped by a plain or thin space are one
    # figure here (one to three digits, then groups of three: a year beside a number, "2019 120", is never joined)
    text = re.sub(r'(?<![\d.,])(\d{1,3})(?:[ \u2009](\d{3}))+(?![\d])', lambda m: re.sub(r'[ \u2009]', '', m.group(0)), text)
    for m in NUMBER.finditer(text):
        if any(_close(v, staff) or _fte_close(v, staff, m.group(1)) for v in _value(m.group(1), m.group(2) or '')):
            spans.append((m.start(), m.end(), False))
    for m in RANGE.finditer(text):
        lo = min(_value(m.group(1)) or {0})
        hi = min(_value(m.group(2)) or {0})
        if lo and hi and lo < hi and lo <= staff <= hi:
            spans.append((m.start(), m.end(), True))
    for m in PLUS.finditer(text):
        if any(v <= staff for v in _value(m.group(1))):
            spans.append((m.start(), m.end(), False))
    return text, spans


def _clause(text, start, end):
    """The clause a figure sits in: the text between the nearest clause breaks, at most WINDOW characters either side."""
    left = text[max(0, start - WINDOW): start]
    breaks = list(CLAUSE_END.finditer(left))
    if breaks:
        left = left[breaks[-1].end():]
    right = text[end: end + WINDOW]
    m = CLAUSE_END.search(right)
    if m:
        right = right[:m.start()]
    return left + text[start:end] + right


LABEL_BEFORE = re.compile(r'(?:(?:employees|employee count|staff|headcount|number of employees|workforce)\s*\**\s*(?:[-–—:|=.]\s*)+\**\s*'
                          r'|\b(?:a |our |its )?(?:team|staff|workforce) of\s+)(?:about\s+|approximately\s+|over\s+|nearly\s+|more than\s+)?$', re.I)
# 2026-10-27 (rr-lane52/55: "a team of 16" and an employee word just past a clause break refused as no headcount): an employee word
# within NEAR characters after the figure ("243 employees", "243 full-time and part-time employees") settles it too
EMPLOYEE_AFTER = re.compile(r'^\s*\+?\s*(?:[a-z-]+\s+){0,4}?(?:employees|staff members|team members|staff|workers|colleagues|people employed)\b', re.I)


def staff_problems(staff, fields, items):
    """(c): the staff figure must be stated in the item the size line cites, and beside it that item must say employees."""
    if not staff:
        return []
    cited = _size_items(fields)
    if not cited:
        # 2026-10-27 (rr-lane7: a verifier wrote `size=1000+@82` on a line of its own for many rounds): say where and what
        return [f'--staff {staff:,}: no size token cites an item: put size=LEVEL@ITEM on the audit: line (e.g. `audit: size=large_1000_plus@82`), '
                f'LEVEL one of large_1000_plus, medium_100_to_999, small_10_to_99, micro_under_10, and ITEM the item that states the employees']
    n = cited[0] if len(cited) == 1 else None
    problems = []
    for n in cited:
        text, spans = _figure_spans((items.get(n) or {}).get('text') or '', staff)
        if not spans:
            problems.append(f'--staff {staff:,}: item [{n}], which the size line cites, does not state {staff:,} (nor a range or "+" figure '
                            f'that contains it): cite the item that states the headcount')
            continue
        banned, clean = set(), False
        for start, end, band in spans:
            # 2026-10-27 (rr-lane16/19: "Employees - 4490" refused for "team members" elsewhere in its clause; "Number of employees | 8800"
            # cut at the table's bar): an employee label right before the figure, joined by a dash, colon, bar or equals, settles it
            if LABEL_BEFORE.search(text[max(0, start - 40):start]) or EMPLOYEE_AFTER.match(text[end:end + 60]):
                clean = True
                break
            clause = _clause(text, start, end)
            found = {w.lower() for w in NOT_EMPLOYEES.findall(clause.replace('team members', 'team'))}
            if found:
                banned |= found
            elif EMPLOYEE_WORDS.search(clause) or (band and re.search(r'employ|staff|company size|headcount', text, re.I)):
                clean = True
                break
        if clean:
            continue
        if banned:
            problems.append(f'--staff {staff:,}: item [{n}], which the size line cites, gives it beside {", ".join(sorted(banned))}, '
                            f'not employees: cite the item that gives the employees (a staff count is employees, not providers, members, volunteers or personnel)')
        else:
            problems.append(f'--staff {staff:,}: item [{n}] states it, but not as employees (no employee word beside it): cite the item that says the employees')
    return problems


# The hold's own reading of a headcount (2026-10-26, after a run read pay, dates and industry counts as staff): the figure
# sits directly beside a word for its employees, before it ("employs 72,000", "Employees * 10,500") or after it ("72,000
# colleagues", "40.000 Mitarbeiterinnen", "10,000+ staff"). Money, percentages, dates and survey or industry counts are not.
EMPLOYEE_NOUN = (r'employees?|staff|colleagues?|team members?|workforce|headcount|' + '|'.join(s + r'\w*' for s in EMPLOYEE_STEMS) +
                 r'|pracownik\w*')
EMP_AFTER = re.compile(r'^\s*\+?\s*(?:[A-Za-z-]+\s+){0,2}?(?:' + EMPLOYEE_NOUN + r')\b', re.I)
EMP_BEFORE = re.compile(r'(?:employs?|employing|employed by|employees?|staff|headcount|workforce|team of|company of|'
                        r'Mitarbeiter\w*|Beschäftigt\w*|number of employees)[\s:|*~≈=]*(?:(?:about|approximately|around|over|more than|nearly|'
                        r'some|roughly|of|with)\s*)?[\s:|*~≈=]*$', re.I)
MONEY_BEFORE = re.compile(r'(?:US\$|A\$|C\$|NZ\$|\$|£|€|USD|EUR|GBP)\s?$')
MONEY_AFTER = re.compile(r'^\s*(?:%|percent|per cent|million|billion|thousand|dollars|euros|pounds|per year|a year)', re.I)
DATE_LIKE = re.compile(r'^\d{6}$|^\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}$')


def largest_employee_figure(evidence_text):
    """The largest headcount the evidence states: a figure directly beside a word for its employees, not money, a percentage,
    a date, a survey's, a population's or an industry's count, not beside providers, members, volunteers or personnel, and
    not above 3,000,000 (Walmart has about 2.1 million). 0 when none. The hold reads this whatever the writer passed
    (2026-10-26: Otis's 72,000 colleagues, TimePartner's 10,500 Mitarbeitern and its table's 10,500 Employees)."""
    return max(employee_figures(evidence_text), default=0)


CONFLICT_BAND = 0.10   # 1.9.0: a headcount within 10% of the answer's own figure does not conflict with it (3,400+ and 3,412 agree)


def employee_figures(evidence_text):
    """Every headcount the text states (see largest_employee_figure), in order of appearance, one per figure."""
    import own_data
    text = _plain(evidence_text)
    found = []
    for m in NUMBER.finditer(text):
        raw = m.group(0)
        values = [v for v in _value(m.group(1), m.group(2) or '') if v <= 3_000_000]
        if not values or DATE_LIKE.match(raw.strip()) or re.match(r'(?:19|20)\d\d$', m.group(1)):
            continue
        before = text[max(0, m.start() - 60): m.start()]
        after = text[m.end(): m.end() + 40]
        if MONEY_BEFORE.search(before) or MONEY_AFTER.match(after) or re.match(r'\s*(?:US\$|A\$|C\$|NZ\$|\$|£|€)', raw):
            continue   # money: "$92,940", "per year", a revenue or pay figure
        if re.search(r'\bper\s+employee\b|revenue|salary|pay\b|\bRaised\b', before[-40:], re.I) or re.search(r'\b[A-Z]{2}\s$', before):
            continue   # revenue per employee; a state and its zip code (NY 10007)
        if re.match(r'\s*(?:employees?|staff|people|workers|colleagues)?\s*(?:laid off|layoffs?|cut|lost|fired|hired|affected|let go)\b', after, re.I):
            continue   # the headcount of a list of layoffs or hires is not this employer's
        if re.match(r'\s*(?:how many|what (?:is|are)|the number of)\b', after, re.I) or \
                re.search(r'\b(?:NAICS|SIC|SOC|ZIP|NPI|EIN|DUNS)(?:\s+codes?)?\s*[:#]?\s*$', before, re.I):
            continue   # a directory's question and its code ("X's NAICS: 62,621 How many employees does X have?", 2026-10-31: three
            # hospices and a physio practice were held as 62,621-staff large employers, four approvals each, on an industry code)
        if re.search(r'\b(?:laying off|lays off|laid off|layoffs? of|cutting|cuts? of|impacted|affected)\s+(?:about|approximately|around|over|'
                     r'more than|nearly|some|roughly|up to)?\s*$', before, re.I):
            continue   # people let go or hit by a breach, not the workforce ("laying off approximately 10,000 employees", 2026-10-31)
        if '<' in before[-20:] or 'http' in text[max(0, m.start() - 40): m.end() + 40]:
            continue   # a link or its address
        if own_data.OTHER_BODY_BEFORE.search(before) or own_data.INDUSTRY_BEFORE.search(before) or \
                re.search(r'\b(?:industry|sector|survey|poll|population|nationwide|statewide)\b', before[-50:], re.I):
            continue
        if re.search(r'\b(?:employment in|grew at a rate|jobs? (?:at|in)|labou?r (?:force|market)|workforce of the (?:county|city|'
                     r'region|state)|total jobs|workforce average)\b', text[max(0, m.start() - 130): m.start()], re.I) \
                or re.match(r'[\s*_]*total jobs\b', after, re.I):
            continue   # an area's employment statistic, not the employer's workforce (2026-10-28, Yavapai County: "employment in
            # Yavapai County, AZ grew at a rate of 1.5%, from 96.7k employees to 98.1k employees" and a Data USA "Workforce" table
            # held the county's 734-staff answer as a 98,100-staff large employer)
        if re.search(r'[\d,.]\+?\s*(?:employees?|staff|workers)\s*$', before, re.I):
            continue   # a size-filter menu's run of band options ("5,001-10,000 employees 10,001+ employees", 2026-10-28, The Emily
            # Program: an aggregator's filter menu made a 1,505-staff employer a 10,001-staff large one); "Employees: 8,200" (a label
            # with no figure before it) still counts
        if not (EMP_AFTER.match(after) or EMP_BEFORE.search(before)):
            continue
        if NOT_EMPLOYEES.search(_clause(text, m.start(), m.end()).replace('team members', 'team')):
            continue
        found.append(int(max(values)))
    return found


def figure_scan(items, cited):
    """1.9.0 (the counts checker's list, manual 1.9.0): the conflicting-figure scan. `items` is the pack ({n: {'text'}}), `cited` the
    item numbers the answer's figure-bearing lines cite. The answer's own headcount is the largest employee figure its cited items
    state (None when they state none). Flagged: each uncited item whose largest employee figure is not within CONFLICT_BAND of that
    figure, or every item that states one when the answer gives none. Returns the flagged numbers, in order."""
    own = [max(employee_figures(str((items.get(n) or {}).get('text') or ''))) for n in sorted(cited)
           if employee_figures(str((items.get(n) or {}).get('text') or ''))]
    answer = max(own) if own else None
    flagged = []
    for n in sorted(items):
        if n in cited:
            continue
        figures = employee_figures(str(items[n].get('text') or ''))
        if not figures:
            continue
        value = max(figures)
        if answer is None or abs(value - answer) > CONFLICT_BAND * answer:
            flagged.append(n)
    return flagged


def problems(summaries, items, fields, staff=0):
    """Every problem of the three checks, as the message lines build refuses with."""
    out = []
    for name in ('audit', 'impact', 'qol'):
        out += summary_problems(name, summaries.get(name, ''), items)
    return out + staff_problems(staff, fields, items)


# (d) 2026-10-26 (checker A: answers cited items whose stored text was missing or only a title, so a claim rested on nothing):
# every item an answer cites (a summary sentence, the head lines' figures, finding and medal levels, the staff and helped
# lines) must be in the pack and say something beyond its title. An item of fewer than STUB_WORDS words is a title with
# nothing after it: a menu entry ("FAQs", "Tuition & Fees"), a case caption, a headline. Measured on 58,991 items of 500
# sampled packs: 0.26% have fewer than six words (1 to 5: 156 items); on the 120 spot-checked answers the rule refuses one
# of the 75 right answers, which cites two such menu entries for its claim, and flags 2 of the 45 wrong ones
# (agent/questions/2026-10-26-spot-published.md; guardrails.md, "Mechanical claim checks").
STUB_WORDS = 6
WORD = re.compile(r"[^\W_][\w'’-]*")
CITE_HEAD = re.compile(r'@(\d+)')
CITE_SUMMARY = re.compile(r'\[(\d+)\]')


def cited_numbers(compact, notme=()):
    """The item numbers an answer's compact cites: @N in its head lines (figures, levels, the helped line), [N] in its summaries,
    less its notme items (namesakes, not evidence) and item 0."""
    head, _, summaries = (compact or '').partition('\n## ')
    found = {int(n) for n in CITE_HEAD.findall(head)} | {int(n) for n in CITE_SUMMARY.findall(summaries)}
    return found - set(notme) - {0}


def empty_cite_problems(cited, items):
    """The refusal lines for cited items that are not in the pack or say nothing beyond a title. Each names the item and asks
    for one that states the claim (the rule is the writer's to act on: cite another item)."""
    out = []
    for n in sorted(cited):
        item = items.get(n)
        if item is None:
            out.append(f'[{n}] isn\'t in the evidence: cite an item that states this')
            continue
        text = str(item.get('text') or '')
        if len(WORD.findall(text)) < STUB_WORDS:
            out.append(f'[{n}] is only a title ("{text.strip()[:60]}"): cite an item that states this')
    return out


# (e) 2026-10-27 (the owner's goal: test the new pipeline and fix what it finds; the dry batch wf-dry1 wrote search narration into
# its summaries, 4 of 6 drafts). Narration: a summary sentence that narrates the search or the evidence, not the employer, is refused
# at add and update-check whether or not it cites an item. Measured on 200 stored answers (python/experiments/gates_2026_10_27/):
# every match there is narration; the refusals are listed in its output file.
NARRATION = (
    (re.compile(r'\bweb search(?:es)?\b', re.I), 'web search'),
    (re.compile(r'\bsearch results?\b', re.I), 'search results'),
    (re.compile(r'\bthe search\b', re.I), 'the search'),
    (re.compile(r'\bin the evidence\b', re.I), 'in the evidence'),
    (re.compile(r'\bthe evidence (?:shows?|showed|states?|said|says|contains?|includes?|lists?|records?|finds?|found|gives?|holds?)\b', re.I),
     'the evidence shows'),
    (re.compile(r'\bno reports? of\b', re.I), 'no reports of'),
)
NARRATION_HOW = ('say the fact itself. An absence is stated only as "No ... is on record in the cited registers [N]", and only when the cited '
                 'item is a register search; otherwise say nothing about what was not found')


def narration_problems(name, text):
    """(e1) one line per summary sentence that narrates the search or the evidence, with the words it matched and the sentence."""
    problems = []
    for sentence in sentences(text or ''):
        for pattern, label in NARRATION:
            if pattern.search(sentence):
                problems.append(f'{name} summary narrates the search or the evidence ("{label}"): "{sentence[:90]}": {NARRATION_HOW}')
                break
    return problems


# (e2) The omission gate. Every item of the pack whose text carries a serious-matter term must be cited by the answer, or listed in
# the head line `considered: N reason; M reason` (reason: notme, other_party, outside_rule <rule>, duplicate_of K, immaterial <why>).
# notme items are not in the pack the gate reads (build removes them first), so they count as considered. ONE list of terms, here.
SERIOUS_TERMS = (
    # deaths
    r'deaths?|died|dies|dying|killed|killing|fatal(?:ity|ities|ly)?|wrongful death|manslaughter|homicide|dead|'
    r'muert\w*|fallec\w*|décès|décédé\w*|mortel\w*|verstorben|gestorben|todesfall\w*|'
    # abuse, assault and harassment
    r'abuse[ds]?|abusive|assault\w*|harass\w*|molest\w*|'
    r'abus|acoso|acosó|harcèlement|belästig\w*|missbrauch|übergriff\w*|'
    # settlements
    r'settle\w*|settlements?|restitution|consent decrees?|plea (?:agreement|deal)s?|'
    r'règlement|vergleich|acuerdo[s]? (?:de )?(?:pago|conciliación)|'
    # lawsuits
    r'lawsuits?|sued|sues|suing|class[- ]actions?|plaintiffs?|litigation|'
    r'demanda[s]?|procès|plainte[s]?|klage\w*|'
    # the Justice Department and the attorney general
    r'DOJ|Department of Justice|attorneys? general|U\.S\. Attorney\w*|'
    # OSHA, citations and penalties
    r'OSHA|citations?|penalt(?:y|ies)|fined|'
    r'multa[s]?|amende[s]?|bußgeld\w*|strafe[n]?|'
    # EEOC and discrimination
    r'EEOC|discriminat\w*|retaliat\w*|discriminaci\w*|diskriminier\w*|'
    # fraud and overbilling
    r'fraud\w*|False Claims|overbill\w*|overcharg\w*|kickbacks?|embezzl\w*|'
    r'fraude|estafa|betrug|'
    # convictions
    r'convicted|conviction|indicted|indictment|sentenced|guilty|'
    r'condena[dns]?|condamn\w*|verurteil\w*|'
    # recalls and warning letters
    r'recalls?|recalled|warning letters?|immediate jeopardy|rappel|rückruf\w*|'
    # data breaches
    r'data breach\w*|ransomware|cyber ?attacks?|hack(?:ed|er|ers)|violaci\w*n de datos|fuite de données|datenpanne\w*'
)
SERIOUS = re.compile(r'\b(?:' + SERIOUS_TERMS + r')\b', re.I)
CONSIDERED_REASONS = ('notme', 'other_party', 'outside_rule', 'duplicate_of', 'immaterial', 'affiliate_unproven', 'namesake', 'lesser_matter')
CONSIDERED_SEGMENT = re.compile(r'^\s*(\d+)\s+(' + '|'.join(CONSIDERED_REASONS) + r')\b\s*(.*?)\s*$')
CONSIDERED_HOW = ('considered: N reason, where reason is other_party <entity>, outside_rule <rule>, duplicate_of K, immaterial <why>, '
                  'affiliate_unproven <entity> (a serious matter naming an affiliate that no item shows to be legally separate), namesake <entity> at <place> '
                  '(a different organisation of a similar name, the place it is at in the item, not the employer\'s), lesser_matter K (a lesser matter '
                  'of the same kind as cited item K, for an employer with more matters than a summary can cite; never a death or abuse) or notme '
                  '(notme for a namesake of an item that is not a serious matter; separate entries with ";")')


def serious_matches(text):
    """The serious-matter words a text carries, lower case, in order of first appearance and without repeats."""
    seen = []
    for m in SERIOUS.finditer(text or ''):
        word = m.group(0).lower()
        if word not in seen:
            seen.append(word)
    return seen


def considered_entries(lines):
    """({item: (reason, detail)}, [problems]) for the `considered:` head lines of an answer."""
    entries, problems = {}, []
    for line in lines or []:
        for segment in str(line).split(';'):
            if not segment.strip():
                continue
            m = CONSIDERED_SEGMENT.match(segment)
            if not m:
                problems.append(f'considered: "{segment.strip()[:60]}" isn\'t a valid entry: {CONSIDERED_HOW}')
                continue
            n, reason, detail = int(m.group(1)), m.group(2), m.group(3).strip()
            if reason in ('outside_rule', 'immaterial') and not detail:
                problems.append(f'considered: {n} {reason} needs its {"rule (e.g. 10.80)" if reason == "outside_rule" else "reason (why it is immaterial)"}')
                continue
            if reason == 'duplicate_of' and not re.fullmatch(r'\d+', detail):
                problems.append(f'considered: {n} duplicate_of needs the number of the item it repeats, e.g. duplicate_of 17')
                continue
            entries[n] = (reason, detail)
    return entries, problems


def omission_flags(considered_lines, items, cited):
    """1.9.0: the omission gate's flags (e2) as data: [(n, matched words)] for each serious-matter item of `items` that the answer
    neither cites (`cited`) nor lists in its `considered:` line. omission_problems words them; manual.py lists them for a checker."""
    entries, _ = considered_entries(considered_lines)
    flags = []
    for n in sorted(items):
        if n in cited or n in entries:
            continue
        words = serious_matches(str(items[n].get('text') or ''))
        if words:
            flags.append((n, words))
    return flags


def grave_set_aside_warnings(considered_lines, items):
    """2026-10-28 (rr-lane124, Sandoz: the Parlodel death matters set aside as immaterial): a warning for each death, abuse or forced or
    child labour item set aside as immaterial or outside_rule, for the verifier and the reviewer to confirm (a warning, not a refusal:
    some are another subject's, a statistic or a page link)."""
    entries, _ = considered_entries(considered_lines)
    out = []
    for n, (reason, detail) in sorted(entries.items()):
        if reason not in ('immaterial', 'outside_rule'):
            continue
        text = str((items.get(n) or {}).get('text') or '')
        words = sorted({m.group(0).lower() for m in GRAVE_WORDS.finditer(text)})
        if words and serious_matches(text):
            out.append(f'considered: {n} {reason} sets aside an item that names {", ".join(words[:3])}: the reviewer confirms it is not a death '
                       f'or abuse tied to the employer (else it is cited and sets the grave and harm levels)')
    return out


def omission_problems(considered_lines, items, cited, set_aside=()):
    """(e2) The omission gate: `items` is the pack ({n: {'text'}}, notme items already removed), `cited` the item numbers the answer
    cites, `set_aside` the numbers of the items its `notme:` line removed from the pack (1.7.1: a serious item set aside is still
    listed in `considered:`, so its number is in the evidence for that line). One line per serious-matter item the answer neither
    cites nor considers, naming its matched words and the line to write."""
    entries, problems = considered_entries(considered_lines)
    for n, (reason, detail) in sorted(entries.items()):
        if n not in items and n not in set_aside:
            problems.append(f'considered: {n} isn\'t in the evidence')
        elif reason == 'duplicate_of' and int(detail) not in items:
            problems.append(f'considered: {n} duplicate_of {detail}: item {detail} isn\'t in the evidence')
        elif reason == 'lesser_matter':
            # 2026-10-28 (rr-lane122: Intel, Allied Universal, Dollar Tree and Panera hold 100 to 200 serious-matter items each, more than a
            # summary can cite): a lesser matter of the same kind as a cited serious item; a death, abuse or forced or child labour is cited
            k = int(re.match(r'\d+', detail).group(0)) if re.match(r'\d+', detail or '') else None
            text = str((items.get(n) or {}).get('text') or '')
            if k is None or k not in cited or k not in items or not serious_matches(str(items[k].get('text') or '')):
                problems.append(f'considered: {n} lesser_matter {detail}: K must be a serious-matter item the answer cites (the matter of the same kind it stands beside)')
            elif GRAVE_WORDS.search(text):
                problems.append(f'considered: {n} lesser_matter: item {n} names a death, abuse or forced or child labour '
                                f'({", ".join(sorted({m.group(0).lower() for m in GRAVE_WORDS.finditer(text)})[:3])}): cite it, or give a reason that holds')
    for n, words in omission_flags(considered_lines, items, cited):
        problems.append(f'[{n}] is a serious matter the answer neither cites nor considers (matched: {", ".join(repr(w) for w in words[:6])}): '
                        f'cite it, or list it in the head line `considered: {n} immaterial <why>` (or outside_rule <rule>, or duplicate_of K); '
                        f'if it is another party\'s matter, `considered: {n} other_party <the entity the item names>`; {CONSIDERED_HOW}')
    return problems


# (e3) 2026-10-27 (9.127.3; the dry batch wf-dry1: a worker declared Shannon Health's Medicare settlement (item 45) and OSHA penalty
# (item 50) "notme", so the omission gate never saw them; the reviewer's warning was the only check). A serious-matter item marked
# notme (in the `notme:` line, or `considered: N notme`) or other_party must give its reason in the head line, naming the other party
# the item itself names (`considered: 45 notme Shannon Clinic is a separate company per item 45`). Where the item also names the
# employer (its distinctive name words, or the name itself), the reason must say the entity is legally separate. Every marking that
# passes is a warning the reviewer reads (the review report lists it: evidence_gateway.marking_lines).
MARKING = 'notme marking: '
CONTESTED = 'CONTESTED AFFILIATE'   # 2026-10-28: a marking that holds its answer for a reviewer
# words that name no one: "Shannon Health" leaves "shannon"; "Lakeside University" leaves "lakeside" (the generic words are one list)
GENERIC_NAME_WORDS = frozenset((
    'a an and at by de del des der die das du el for from in la las le les los of on the to und von y '
    'health healthcare medical hospital hospitals clinic clinics center centre centers care '
    'inc incorporated llc ltd limited corp corporation co company companies group holdings plc gmbh ggmbh ag sa srl nv bv '
    'university universities college colleges school schools district districts county city state national public '
    'services service solutions partners partnership foundation trust system systems association society council authority '
    'department international global usa us america american').split())
NAME_LEAD = re.compile(r"[A-Z][\w&'’-]*(?:\s+[A-Z][\w&'’-]*)*")


def norm_words(text):
    return re.findall(r'[a-z0-9]+', (text or '').lower())


def distinctive_name_words(key):
    """The employer's own distinctive words: its key's words less the generic ones (2+ letters)."""
    return [w for w in norm_words(key) if w not in GENERIC_NAME_WORDS and len(w) >= 2]


def names_employer(key, text):
    """True when the text names the employer: one of its distinctive words, or its whole key, stands in it (word by word)."""
    words = norm_words(text)
    if set(distinctive_name_words(key)) & set(words):
        return True
    phrase = norm_words(key)
    return bool(phrase) and (' ' + ' '.join(phrase) + ' ') in (' ' + ' '.join(words) + ' ')


def names_in(entity, text):
    """True when the entity's words stand in the text, in order."""
    phrase = norm_words(entity)
    return bool(phrase) and (' ' + ' '.join(phrase) + ' ') in (' ' + ' '.join(norm_words(text)) + ' ')


GRAVE_WORDS = re.compile(r'\b(?:deaths?|died|dies|killed|fatal\w*|abuse\w*|sexual\w*|assault\w*|rape\w*|molest\w*|exploitation|child labou?r|forced labou?r)\b', re.I)


def notme_marking_problems(key, notme_numbers, considered_lines, full_items, loc=''):
    """(problems, markings) of the notme / other_party markings of serious-matter items. `full_items` is the whole pack (the items a
    notme line removes included); a marked item that carries no serious term is not checked here."""
    entries, _ = considered_entries(considered_lines)
    problems, markings = [], []
    candidates = set(notme_numbers) | {n for n, (reason, _) in entries.items() if reason in ('notme', 'other_party', 'affiliate_unproven', 'namesake')}
    for n in sorted(candidates):
        if n not in full_items:
            continue
        text = str(full_items[n].get('text') or '')
        words = serious_matches(text)
        if not words:
            continue
        reason, detail = entries.get(n, (None, ''))
        # 1.7.1, the one rule (manual shared rules, "Namesakes and other parties"): a serious-matter item set aside as another party's
        # is listed as `considered: N other_party <the entity the item names>`, and that is the only reason it may carry. The `notme:`
        # line removes the item from the pack, and this entry says whom; `notme` as a reason, or the line alone, does not.
        named = f'serious matter ({", ".join(repr(w) for w in words[:4])})'
        if reason == 'notme':
            problems.append(f'[{n}] is a {named} set aside with `considered: {n} notme`: the reason for a serious matter is `other_party`. '
                            f'Write `considered: {n} other_party <the entity the item names>` instead (a notme line alone does not say whom)')
            continue
        if reason == 'namesake':
            # 2026-10-28 (rr-lane103: the national Genesis HealthCare chain on Zanesville's `genesis healthcare system`; Compass Minerals
            # and Compass Medical on `compass`): a different organisation whose name is the employer's or a form of it can be set aside
            # only with the place the item puts it at, which must be in the item and not in the employer's own `loc:` line
            name, _, place = (detail or '').partition(' at ')
            name, place = name.strip().rstrip('.,;'), place.strip().rstrip('.,;')
            if not name or not place or not names_in(name, text):
                problems.append(f'[{n}] (namesake) needs the other organisation as item {n} names it and the place the item puts it at: '
                                f'`considered: {n} namesake Genesis HealthCare at Kennett Square, Pennsylvania`')
                continue
            if place.lower() not in text.lower():
                problems.append(f'[{n}] (namesake) gives the place "{place}", which item {n} does not state: give the place the item itself names')
                continue
            if loc and any(w and w.lower() in loc.lower() for w in re.split(r'[,;]\s*', place) if len(w) > 2):
                problems.append(f'[{n}] (namesake) puts {name} at "{place}", which is the employer\'s own place (loc: {loc[:60]}): a matter there is '
                                f'the employer\'s unless an item shows otherwise')
                continue
            markings.append({'n': n, 'reason': reason, 'entity': f'{name} at {place}', 'employer_named': True, 'words': words, 'unproven': False})
            continue
        if reason == 'affiliate_unproven':
            # 2026-10-27 (rr-lane72..75: AMN Services, LLC; Carl Zeiss Meditec; Nexus Recovery Center, Inc.): a matter naming an affiliate
            # that no item shows to be legally separate could be neither cited (ruling 3) nor set aside, and the final verify failed. It is
            # set aside with the affiliate named, not counted, and the reviewer (who reads every held answer) decides.
            # the whole name as written (rr-lane81: NAME_LEAD stops at "&", so "Brown & Brown PC" read as "Brown", the employer's own word)
            entity = re.split(r'\s+(?:\(|per item|—|-\s)', (detail or '').strip(), maxsplit=1)[0].strip().rstrip('.,;')
            if not entity or not names_in(entity, text):
                problems.append(f'[{n}] (affiliate_unproven) must name the affiliate item {n} itself names, e.g. '
                                f'`considered: {n} affiliate_unproven AMN Services, LLC`')
                continue
            bare = lambda name: {w for w in re.findall(r"[a-z0-9&']+", name.lower()) if w not in LEGAL_FORMS and w != 'the'}
            # the employer itself, or a shorter form of its name, is never its own affiliate: its matter is cited (rv-batch16: "Nexus
            # Recovery Center, Inc" set aside on Nexus Family Recovery Center's key hid a ruling against it in an abuse suit). A longer
            # name holding the employer's (Carl Zeiss Meditec on `zeiss`) can be an affiliate.
            # rv-batch17 (AMN: O'Sullivan v. AMN Services, Inc. also names AMN Healthcare Services Inc. among the defendants): an item that
            # names the employer itself outside the affiliate's own name is the employer's matter, cited
            rest = re.sub(re.escape(entity), ' ', text, flags=re.I)
            grave = sorted({m.group(0).lower() for m in GRAVE_WORDS.finditer(text)})
            # 2026-10-28 (rr-lane131..142: all 7 failures, Johns Hopkins, CAE, Magellan, Lennar, Westlake, Clark Construction, Pilgrim's):
            # an item naming a distinct affiliate (Westlake Vinyls Company, Lennar Homes LLC) that also names the employer could be neither
            # set aside nor cited (the verifiers read ruling 3 as forbidding it), and the employer failed. Unless it names a death or abuse (the
            # Nexus case, rv-batch16: then it is cited against the employer), it is now a CONTESTED marking: not counted, and the answer
            # is held for a reviewer whatever the hold switch says (hand_score.add), who decides with the item in front of them.
            if bare(entity) and bare(entity) <= bare(key):   # the employer itself (AMN Healthcare, Inc. on amn healthcare): cited
                problems.append(f'[{n}] (affiliate_unproven) names the employer itself ("{entity}", every word of it in the employer\'s name): '
                                f'its own matter is cited, not set aside')
                continue
            contested = f'item {n} names the employer itself as well as {entity}' if names_employer_phrase(key, rest) else ''
            # rv-batch23 (Westlake: a wrongful-death suit against "Westlake Chemical", the group's own former name, set aside as an
            # affiliate's): a death or abuse matter whose affiliate name holds every word of the employer's own is cited against it
            if grave and bare(key) and bare(key) <= bare(entity):
                problems.append(f'[{n}] (affiliate_unproven) "{entity}" holds the employer\'s whole name and the item names '
                                f'{", ".join(grave[:3])}: a death or abuse matter is cited against the employer unless an item shows the '
                                f'entity is a separate company (then other_party with that item)')
                continue
            if contested and grave:
                problems.append(f'[{n}] (affiliate_unproven) {contested}, and the item names {", ".join(grave[:3])}: a death or abuse matter '
                                f'naming the employer is cited against it (or its reason is other_party with the item that shows the separation)')
                continue
            markings.append({'n': n, 'reason': reason, 'entity': entity, 'employer_named': True, 'words': words, 'unproven': True,
                             'grave': grave, 'contested': contested})
            continue
        if reason != 'other_party':
            if n in notme_numbers:
                problems.append(f'[{n}] is a {named} removed by your `notme:` line with no `considered: {n} other_party <entity>`: '
                                f'add `considered: {n} other_party <the entity the item names>` (a notme line alone does not say whom)')
            else:
                problems.append(f'[{n}] is a {named} declared another party\'s with no such reason: write `considered: {n} other_party '
                                f'<the entity the item names>`, or cite it, or give its reason (immaterial, outside_rule, duplicate_of)')
            continue
        match = NAME_LEAD.match(detail or '')
        entity = match.group(0) if match else ''
        if not entity:
            problems.append(f'[{n}] (other_party) names no other party: its reason must name the entity the item names, e.g. '
                            f'`considered: {n} other_party Shannon Clinic is a separate company per item {n}`')
            continue
        if not names_in(entity, text):
            problems.append(f'[{n}] (other_party) names "{entity}", which item {n} doesn\'t name: the reason names the other party the item itself gives')
            continue
        # 2026-10-27 (rr-lane41..45: other YMCAs' breaches, Catholic Charities of Rochester and of Cleveland, other "Women's Care"
        # clinics, St. Coletta's of Illinois): an item names the employer only when it names its whole distinctive phrase, as the
        # separation rule reads it since 9.128.4 (names_employer_phrase), not when it shares one word of a federated or common name
        # 2026-10-28 (rr-lane92: "Wayne Johnson Electric" on `johnson electric`): a party whose name holds the employer's whole name after
        # other words is another company whose name contains it, and the employer is named only where its phrase stands outside that name.
        # A name that starts with the employer's own brand ("Shannon Clinic" on `shannon health`) is still read as the employer's.
        core = ' '.join(w for w in re.findall(r"[a-z0-9&']+", key.lower()) if w not in LEGAL_FORMS and w != 'the')
        bare_entity = ' '.join(re.findall(r"[a-z0-9&']+", entity.lower()))
        prefixed = bool(core) and bare_entity.find(core) > 0
        employer = names_employer_phrase(key, re.sub(re.escape(entity), ' ', text, flags=re.I) if prefixed else text)
        if employer and not re.search(r'\bseparate\b', detail, re.I):
            problems.append(f'[{n}] (other_party) is an item that names the employer itself, so a marking needs the legally separate entity and '
                            f'the words that say so: `considered: {n} other_party {entity} is a separate company per item {n}`')
            continue
        markings.append({'n': n, 'reason': reason, 'entity': entity, 'employer_named': employer, 'words': words})
    return problems, markings


# 2.0.0 (the `legally separate` rule, 9.128.3; the dry batch's China Development Financial (KGI Trading and KGI Asia, items 220 and 257)
# and Drybar Products: items set aside as separate companies that no item states). A reason (any considered entry, notme or not) that says an
# entity is legally separate must name, by its number, an item that states it: a subsidiary, a separate company, its own registration.
LEGAL_CLAIM = re.compile(r"legally separate|separate legal (?:entity|person|company)|a separate (?:legal )?(?:entity|company|corporation|business)|"
                         r"\bsubsidiar(?:y|ies)\b|wholly[- ]owned|its own (?:registration|company|legal)|separately (?:registered|incorporated)|"
                         r"registered (?:separately|on its own)", re.I)
# the words an item must state for its number to support the claim (a subsidiary, a separate company, its own registration)
SEPARATE_STATEMENT = re.compile(r"\bsubsidiar(?:y|ies)\b|wholly[- ]owned|\bseparate (?:legal )?(?:entity|entities|company|companies|corporation|"
                                r"business|firm)\b|legally separate|separate legal (?:entity|person)|registered (?:separately|on its own|as a separate)|"
                                r"its own (?:registration|registered|company registration|company number)|registration (?:number|no\.?)|"
                                r"company (?:number|registration|no\.?)|incorporated (?:separately|as a separate)|parent company|holding company|a separate company|"
                                r"registered (?:in|under|with) [A-Z]\w+|registered office|trading name of|a division of|a unit of",
                                re.I)


LEGAL_FORM_WORDS = frozenset(('ltd', 'limited', 'inc', 'incorporated', 'llc', 'co', 'corp', 'corporation', 'plc', 'gmbh', 'sa', 'pty', 'company'))


def names_entity(entity: str, text: str) -> bool:
    """2.0.0: the entity's words stand in the text, in order, with the legal form ignored (Ltd and Limited are one word here)."""
    phrase = [w for w in norm_words(entity) if w not in LEGAL_FORM_WORDS]
    words = [w for w in norm_words(text) if w not in LEGAL_FORM_WORDS]
    return bool(phrase) and (' ' + ' '.join(phrase) + ' ') in (' ' + ' '.join(words) + ' ')


# 2.3.0 (9.128.4, the coordinator after batch 8): the separation item is needed only where the item can be the employer's, or where the
# answer calls the entity a parent, subsidiary or affiliate. Batch 8's Forrest General refusals were namesakes (R & R Metal Erectors, Life
# Care Centers, a plaintiff named Forrest) and Nextep HR's were Nextep, Inc. (an Oklahoma PEO, Inc.) against a French SAS: each names
# no employer phrase, or states a legal form and a country different from the employer's own, so it may be set aside as another party.
PARENT_CALL = re.compile(r"\b(?:parent|subsidiar(?:y|ies)|affiliates?|affiliated|sister compan(?:y|ies)|division of|unit of|owned by|owns)\b", re.I)
FORM_OF = {'inc': 'inc', 'incorporated': 'inc', 'llc': 'llc', 'ltd': 'ltd', 'limited': 'ltd', 'corp': 'corp', 'corporation': 'corp',
           'plc': 'plc', 'gmbh': 'gmbh', 'sas': 'sas', 'sarl': 'sarl', 'pty': 'pty', 'bv': 'bv', 'nv': 'nv', 'llp': 'llp', 'pvt': 'pvt'}
US_STATES = ('alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa kansas '
             'kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada new hampshire '
             'new jersey new mexico new york north carolina north dakota ohio oklahoma oregon pennsylvania rhode island south carolina '
             'south dakota tennessee texas utah vermont virginia washington west virginia wisconsin wyoming').split(' ')
COUNTRY_OF = {**{w: 'united states' for w in ('united states', 'usa', 'u s a', 'america', 'american')},
              **{w: 'united states' for w in US_STATES},
              **{w: 'france' for w in ('france', 'french')}, **{w: 'germany' for w in ('germany', 'german')},
              **{w: 'united kingdom' for w in ('united kingdom', 'uk', 'england', 'british', 'scotland', 'wales')},
              **{w: 'canada' for w in ('canada', 'canadian')}, **{w: 'australia' for w in ('australia', 'australian')},
              **{w: 'india' for w in ('india', 'indian')}, **{w: 'china' for w in ('china', 'chinese')},
              **{w: 'hong kong' for w in ('hong kong',)}, **{w: 'singapore' for w in ('singapore',)},
              **{w: 'netherlands' for w in ('netherlands', 'dutch')}, **{w: 'belgium' for w in ('belgium', 'belgian')},
              **{w: 'japan' for w in ('japan', 'japanese')}, **{w: 'mexico' for w in ('mexico', 'mexican')},
              **{w: 'spain' for w in ('spain', 'spanish')}, **{w: 'italy' for w in ('italy', 'italian')},
              **{w: 'ireland' for w in ('ireland', 'irish')}, **{w: 'sweden' for w in ('sweden', 'swedish')},
              **{w: 'switzerland' for w in ('switzerland', 'swiss')}, **{w: 'brazil' for w in ('brazil', 'brazilian')},
              **{w: 'south korea' for w in ('south korea', 'korea')}, **{w: 'new zealand' for w in ('new zealand',)},
              **{w: 'south africa' for w in ('south africa',)}, **{w: 'israel' for w in ('israel',)}}
COUNTRY_PHRASES = sorted(COUNTRY_OF, key=len, reverse=True)


def stated_forms(text) -> set:
    """The legal forms a text states (Inc, Ltd, SAS, GmbH ...), by their one name."""
    return {FORM_OF[w] for w in norm_words(text) if w in FORM_OF}


def stated_countries(text) -> set:
    """The countries a text states, US states included (as the United States), by their one name."""
    padded = ' ' + ' '.join(norm_words(text)) + ' '
    found = set()
    for phrase in COUNTRY_PHRASES:
        if ' ' + ' '.join(norm_words(phrase)) + ' ' in padded:
            found.add(COUNTRY_OF[phrase])
    return found


def names_employer_phrase(key: str, text: str) -> bool:
    """2.3.0 (9.128.4): the item names the employer: its distinctive words stand together in order ("Forrest General"), or its whole name
    does (legal form ignored). A single word of a name that is also a person's (a plaintiff named Forrest) is not the employer's name."""
    words = norm_words(text)
    distinctive = distinctive_name_words(key)
    if distinctive and (' ' + ' '.join(distinctive) + ' ') in (' ' + ' '.join(words) + ' '):
        return True
    return names_entity(key, text)


def employer_facts(key: str, full_items) -> tuple:
    """(legal forms, countries) the employer's own items state: the items whose text names the employer's whole name."""
    forms, countries = set(), set()
    for item in full_items.values():
        text = str(item.get('text') or '')
        if names_entity(key, text):
            forms |= stated_forms(text)
            countries |= stated_countries(text)
    return forms, countries


def other_company(key: str, text: str, facts) -> bool:
    """2.3.0 (9.128.4): the item names only a different company: it names no employer phrase, or it states a legal form and a country that
    both differ from the employer's own (the forms and countries its own items state)."""
    if not names_employer_phrase(key, text):
        return True
    forms, countries = stated_forms(text), stated_countries(text)
    emp_forms, emp_countries = facts
    return bool(forms and emp_forms and countries and emp_countries
                and not (forms & emp_forms) and not (countries & emp_countries))


def calls_parent(entity: str, detail: str, answer: str) -> bool:
    """2.3.0 (9.128.4): the reason, or a sentence of the answer, calls the entity a parent, subsidiary or affiliate."""
    if entity and PARENT_CALL.search(detail or '') and names_entity(entity, detail or ''):
        return True
    if not entity:
        return bool(PARENT_CALL.search(detail or ''))
    for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z"“(\[])|\n', answer or ''):   # not after an abbreviation ("Nextep, Inc. is")
        if PARENT_CALL.search(sentence) and names_entity(entity, sentence):
            return True
    return False


def legal_separation_problems(key: str, considered_lines, full_items, answer: str = '') -> list:
    """2.0.0: the problems with the legally separate claims of the `considered:` reasons. A reason whose words say an entity is legally
    separate must give the number of an item in the pack (full_items, the notme items included) that states it: it names the entity and says
    it is a subsidiary, a separate company or registered on its own. Otherwise the reason is refused.
    2.3.0 (9.128.4): the claim is checked only where the item can be the employer's (names_employer_phrase, other_company) or the answer
    (ANSWER, its text) calls the entity a parent, subsidiary or affiliate (calls_parent); an item naming only another company is set aside."""
    entries, _ = considered_entries(considered_lines)
    problems = []
    facts = employer_facts(key, full_items) if full_items else (set(), set())
    for n, (reason, detail) in sorted(entries.items()):
        if not LEGAL_CLAIM.search(detail or ''):
            continue
        match = NAME_LEAD.match(detail or '')
        entity = match.group(0) if match else ''
        item_text = str(full_items[n].get('text') or '') if n in full_items else ''
        if not (calls_parent(entity, detail, answer) or (item_text and not other_company(key, item_text, facts))):
            continue   # 9.128.4: another company's matter, its item names no employer phrase (or another legal form and country)
        # the items that can support the claim: the numbers the reason names that are in the pack (a year is not an item), and the item the
        # line is about (its own number, which the line cites: a marked item that states the separation supports its own marking)
        candidates = [n] + [int(x) for x in re.findall(r'\d+', detail or '') if int(x) in full_items and int(x) != n]
        notes = []
        for k in candidates:
            text = str(full_items[k].get('text') or '')
            if not SEPARATE_STATEMENT.search(text):
                notes.append(f'item {k} states no separate company, subsidiary or registration')
            elif entity and not names_entity(entity, text):
                notes.append(f'item {k} doesn\'t name {entity}')
            else:
                break
        else:
            problems.append(f'[{n}] ({reason}) says {entity or "the entity"} is legally separate with no item that states it'
                            f'{" (" + "; ".join(notes) + ")" if notes else ""}: say which item shows it is a separate legal entity, or cite the matter')
    return problems


def marking_line(marking):
    """The warning a reviewer reads (and the review report lists) for one accepted marking."""
    if marking.get('reason') == 'namesake':
        return (f'{MARKING}[{marking["n"]}] namesake {marking["entity"]} (serious terms {", ".join(repr(w) for w in marking["words"][:4])}): '
                f'a different organisation of a similar name, at a place that is not the employer\'s; the reviewer confirms it before release')
    if marking.get('unproven'):
        grave = (f' GRAVE TERMS in the item ({", ".join(marking["grave"][:4])}): read it whole before release.' if marking.get('grave') else '')
        if marking.get('contested'):
            return (f'{MARKING}[{marking["n"]}] affiliate_unproven {marking["entity"]} {CONTESTED}: {marking["contested"]} (serious terms '
                    f'{", ".join(repr(w) for w in marking["words"][:4])}). It is NOT counted against the employer, and the answer is held '
                    f'for this decision: release as is only if the item shows a separate company; else fix it to cite the matter, or reask')
        return (f'{MARKING}[{marking["n"]}] affiliate_unproven {marking["entity"]}{grave} (serious terms '
                f'{", ".join(repr(w) for w in marking["words"][:4])}): the matter names an affiliate no item shows to be legally separate, and '
                f'it is NOT counted against the employer. The reviewer decides: release as is if the affiliate is a separate company, or '
                f'reask (with the item) if it is the employer itself')
    named = 'the item names the employer too, and says the entity is separate' if marking['employer_named'] else 'the item names no employer word'
    return (f'{MARKING}[{marking["n"]}] {marking["reason"]} {marking["entity"]} ({named}; serious terms '
            f'{", ".join(repr(w) for w in marking["words"][:4])}): the reviewer confirms it is another party\'s matter before release')


# (h) Claims with exact source spans (9.128.0, safeguards plan item H, 2026-10-27). The dry batch wf-dry1 found the typical
# substantive error: a sentence adds a fact or qualifier that its cited item does not state ("earnings", "recent", "out of 100",
# "its leader", a table about another company). A hidden support line per cited item carries the excerpt the sentence rests on:
#   support: S3 [13] "the exact words of item 13 that the sentence rests on"
# S# numbers the summary sentences in order: audit, then impact, then qol. The excerpt is copied from the item text the
# gateway printed (an exact substring after whitespace and quote normalisation, 4 to 40 words). Each figure, proper noun and
# qualifier word of a sentence must appear in at least one of its own excerpts; a cited item needs its support line. The
# support lines are never shown to visitors: build keeps them out of the stored answer (only the summaries and fields go on).
SUMMARY_NAMES = ('audit', 'impact', 'qol')
SUPPORT_LINE = re.compile(r'^S(\d+)\s+\[(\d+)\]\s+(?:"|“)(.*)(?:"|”)\s*$')
SUPPORT_WORDS = (4, 40)
QUALIFIERS = ('recent', 'earnings', 'leader', 'chief', 'largest', 'most', 'first', 'only', 'always', 'never', 'all', 'every',
              'average', 'top', 'best', 'award', 'accredited')   # "out of" is a phrase, checked apart
QUALIFIER_PHRASES = (('out of', re.compile(r'\bout of\b', re.I)),)
# Capitalised words that open a clause and name no one: never a proper noun, wherever they stand.
CAPITAL_STOP = frozenset((
    'a', 'an', 'the', 'it', 'its', 'this', 'that', 'these', 'those', 'in', 'on', 'at', 'for', 'with', 'by', 'from', 'of', 'to', 'and',
    'or', 'but', 'as', 'if', 'when', 'while', 'where', 'which', 'who', 'nor', 'also', 'however', 'after', 'before', 'since', 'under',
    'over', 'both', 'each', 'several', 'many', 'some', 'no', 'not', 'web', 'he', 'she', 'they', 'we', 'his', 'her', 'their', 'our',
    'there', 'here', 'other', 'later', 'earlier', 'yet', 'so', 'then', 'still', 'even', 'instead', 'despite', 'although', 'because',
    'such', 'any', 'overall', 'four', 'three', 'two', 'one', 'five', 'six', 'seven', 'eight', 'nine', 'ten'))
ALPHA_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")


def normalise_quotes(text):
    """Whitespace collapsed; curly quotes read as straight ones (the support excerpt's normalisation)."""
    text = re.sub(r'[“”„‟]', '"', text or '')
    text = re.sub(r'[‘’‚‛]', "'", text)
    return ' '.join(text.split())


def _stem(word):
    """A light stem, the same on both sides of a match: earnings and earned, employees and employee, recently and recent."""
    w = word.lower()
    for suffix in ('ings', 'ing', 'ed', 'ly', 's'):
        if w.endswith(suffix) and len(w) - len(suffix) >= 4 and not w.endswith('ss'):
            return w[:-len(suffix)]
    return w


def _parts(word):
    """A word's parts for matching: 'Mid-States' is 'mid' and 'states'; an apostrophe ends a possessive."""
    return [p for p in re.split(r"[-'’]", word) if len(p) >= 2]


MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')
ISO_DATE = re.compile(r'\b((?:19|20)\d\d)-(\d{2})-(\d{2})\b')
# A word the sentence may use for one the excerpt writes another way (the same fact): the state and its postal code, a chief
# executive's CEO. Read on both sides of a match.
_STATES = ('alabama AL', 'alaska AK', 'arizona AZ', 'arkansas AR', 'california CA', 'colorado CO', 'connecticut CT', 'delaware DE',
           'florida FL', 'georgia GA', 'hawaii HI', 'idaho ID', 'illinois IL', 'indiana IN', 'iowa IA', 'kansas KS', 'kentucky KY',
           'louisiana LA', 'maine ME', 'maryland MD', 'massachusetts MA', 'michigan MI', 'minnesota MN', 'mississippi MS',
           'missouri MO', 'montana MT', 'nebraska NE', 'nevada NV', 'new hampshire NH', 'new jersey NJ', 'new mexico NM',
           'new york NY', 'north carolina NC', 'north dakota ND', 'ohio OH', 'oklahoma OK', 'oregon OR', 'pennsylvania PA',
           'rhode island RI', 'south carolina SC', 'south dakota SD', 'tennessee TN', 'texas TX', 'utah UT', 'vermont VT',
           'virginia VA', 'washington WA', 'west virginia WV', 'wisconsin WI', 'wyoming WY', 'ontario ON', 'toronto TO')
_PAIRS = [('chief', 'ceo'), ('us', 'usa'), ('united states', 'us')]
for _state in _STATES:
    _name, _, _code = _state.rpartition(' ')
    _PAIRS.append((_name, _code.lower()))
LEGAL_FORMS = frozenset(('limited', 'ltd', 'inc', 'llc', 'llp', 'plc', 'corp', 'corporation', 'company', 'co', 'gmbh', 'ag', 'bv', 'nv',
                         'sa', 'sas', 'pty', 'pte', 'lp', 'incorporated', 'cic', 'ltda', 'oy', 'ab', 'spa', 'srl'))
SCALE_OF = re.compile(r'(\d[\d,.]*)\s*out of\s*(\d[\d,.]*)', re.I)
EQUIVALENT = {}   # by stem, both ways
for _a, _b in _PAIRS:
    EQUIVALENT.setdefault(_stem(_a), set()).add(_stem(_b))
    EQUIVALENT.setdefault(_stem(_b), set()).add(_stem(_a))


def excerpt_stems(excerpt):
    """The stems of an excerpt's words: dotted acronyms read as one (U.S. is US), an ISO date gives its month's name, and each
    part of a compound counts (Mid-States is mid and states)."""
    text = re.sub(r'\b([A-Za-z])\.(?=[A-Za-z]\b)', r'\1', excerpt or '')
    out = set()
    for word in ALPHA_WORD.findall(text):
        for part in _parts(word):
            out.add(_stem(part))
    for year, month, _ in ISO_DATE.findall(text):
        if 1 <= int(month) <= 12:
            out.add(MONTHS[int(month) - 1])
            out.add(year)
    return out


def _haystacks(item):
    """The texts an excerpt may be copied from: the item's text, and the line the gateway printed (`domain date: text`, as
    evidence_gateway items and view print it; 1.7.2: the colon after the date is part of the printed line)."""
    text = item.get('text') or ''
    printed = f"{item.get('domain') or ''} {item.get('date') or ''}: {text}"
    return (normalise_quotes(text), normalise_quotes(printed))


def excerpt_in_item(excerpt, item):
    """True when the excerpt is an exact substring of the item (its text, or the line the gateway printed)."""
    needle = normalise_quotes(excerpt)
    return any(needle and needle in hay for hay in _haystacks(item))


def requirements(sentence, key=''):
    """What a summary sentence asserts that its support must show: (kind, label, detail) tuples. kind 'figure' (detail: the
    tokens() reading), 'name' (a proper noun: capitalised, not the first word, not a stop word, not the employer's own name),
    'qualifier' (a word of QUALIFIERS) and 'phrase' ("out of")."""
    body = CITATION.sub(' ', sentence)
    out = [('figure', digits, (values, approx, sig, is_year)) for values, approx, sig, digits, is_year in tokens(body) if values]
    # "76 out of 100": tokens() reads a rating's numerator and skips its scale, so the scale is a figure of its own here
    for m in SCALE_OF.finditer(body):
        for values, approx, sig, digits, is_year in tokens(m.group(2)):
            if values:
                out.append(('figure', digits, (values, approx, sig, is_year)))
    own = {w for w in re.split(r'\s+', key.lower()) if w}
    words = list(ALPHA_WORD.finditer(body))
    stems_of_qualifiers = {_stem(q) for q in QUALIFIERS}
    seen = set()
    for i, m in enumerate(words):
        word = m.group(0)
        lowered = word.lower()
        for part in _parts(word):
            stem = _stem(part)
            if stem in stems_of_qualifiers and ('qualifier', stem) not in seen:
                seen.add(('qualifier', stem))
                out.append(('qualifier', part.lower(), stem))
        if i == 0 or not word[:1].isupper() or lowered in CAPITAL_STOP or lowered in LEGAL_FORMS:
            continue
        for part in _parts(word):
            if part[:1].isupper() and part.lower() not in own and part.lower() not in CAPITAL_STOP:
                if ('name', part.lower()) not in seen:
                    seen.add(('name', part.lower()))
                    out.append(('name', part, _stem(part)))
    for label, regex in QUALIFIER_PHRASES:
        if regex.search(body):
            out.append(('phrase', label, label))
    return out


def satisfied(requirement, excerpts_text, excerpt_figures, stems, header_years=frozenset()):
    """header_years: the years of the cited items' printed capture dates (1.7.2). A year figure of the sentence is also shown by one
    of them (within one year, as summary_problems' date rule): an old capture's date is in its header, not always in its body."""
    kind, label, detail = requirement
    if kind == 'figure':
        values, approx, sig, is_year = detail
        return _stated(values, approx, sig, is_year, excerpt_figures, header_years)
    if kind in ('qualifier', 'name'):
        if detail in stems:
            return True
        return any(alt in stems for alt in EQUIVALENT.get(detail, ()))
    return bool(QUALIFIER_PHRASES[0][1].search(excerpts_text))


MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')


def unmet(sentence, excerpts, key='', dates=(), urls=()):
    """The requirements of a sentence that none of its excerpts shows, as labels. dates (1.7.2): the printed capture dates of the
    items the sentence cites. A month name or a year in the sentence is shown by its item's date as well as by an excerpt; a date
    supports only dates (a figure that is not a year is not shown by a capture date). 2026-10-27 (rr-lane51..55: 42 "Indeed" and 42
    "Glassdoor" refusals): an ISO date shows its month's name, and a name the cited item's own web address holds (indeed.com,
    irs.gov, projects.propublica.org, reveliolabs.com) is shown by it: the source is named by its site."""
    text = ' '.join(excerpts)
    figs = figures(text)
    stems = excerpt_stems(text)
    header_years = frozenset(_years(dates))
    for d in dates:
        stems |= excerpt_stems(d or '')
        for month in re.findall(r'\b(?:19|20)\d\d-(\d\d)(?:-\d\d)?\b', d or ''):
            if 1 <= int(month) <= 12:
                stems |= excerpt_stems(MONTHS[int(month) - 1])
    hosts = [label for url in urls for label in re.split(r'[.\-]', (re.match(r'^(?:[a-z]+://)?([^/?#]+)', (url or '').lower()) or [None, ''])[1])
             if label and label not in ('www', 'com', 'org', 'net', 'gov', 'edu')]
    return [req for req in requirements(sentence, key) if not satisfied(req, text, figs, stems, header_years)
            and not (req[0] == 'name' and len(req[1]) >= 3 and any(req[1].lower() in host for host in hosts))]


def numbered_sentences(summaries):
    """[(S#, name, sentence, cited item numbers)] for the three summaries, in the order the support lines number them."""
    out = []
    for name in SUMMARY_NAMES:
        for sentence in sentences(summaries.get(name, '')):
            out.append((len(out) + 1, name, sentence, cited_items(sentence)))
    return out


def support_problems(key, summaries, items, fields):
    """(h) Each support line's excerpt is an exact substring of its item (4 to 40 words); each cited item of a sentence has a
    support line; each figure, proper noun and qualifier of a sentence is in at least one of the sentence's excerpts. One
    message per fault, naming the sentence and the word that is missing."""
    problems = []
    numbered = numbered_sentences(summaries)
    by_s = {s: (name, sentence, cites) for s, name, sentence, cites in numbered}
    supports = {}
    for line in fields.get('support', []):
        m = SUPPORT_LINE.match(line.strip())
        if not m:
            problems.append(f'support line "{line[:80]}" isn\'t `support: S# [N] "excerpt"` (S# a summary sentence, N its item)')
            continue
        s, n, excerpt = int(m.group(1)), int(m.group(2)), m.group(3)
        if s not in by_s:
            problems.append(f'support S{s} [{n}]: S{s} is no summary sentence (they are S1 to S{len(numbered)}: audit, then impact, '
                            f'then qol, in order)')
            continue
        name, sentence, cites = by_s[s]
        words = len(normalise_quotes(excerpt).split())
        if n not in cites:
            problems.append(f'support S{s} [{n}]: that sentence ("{sentence[:70]}") doesn\'t cite [{n}]')
            continue
        if not SUPPORT_WORDS[0] <= words <= SUPPORT_WORDS[1]:
            problems.append(f'support S{s} [{n}]: the excerpt has {words} words (4 to 40 asked): quote the words the sentence rests on')
            continue
        if n not in items:
            continue   # build's own check names an item that isn't in the evidence
        if not excerpt_in_item(excerpt, items[n]):
            problems.append(f'support S{s} [{n}]: "{excerpt[:70]}" is not in item [{n}] as printed: copy it exactly from the item text '
                            f'the gateway printed')
            continue
        supports.setdefault(s, {}).setdefault(n, []).append(excerpt)
    for s, name, sentence, cites in numbered:
        if not cites:
            continue
        for n in sorted(cites):
            if n in items and n not in supports.get(s, {}):
                problems.append(f'{name} S{s} "{sentence[:70]}" cites [{n}] but has no support line for [{n}]: add `support: S{s} [{n}] "..."` '
                                f'with the words of item [{n}] the sentence rests on')
        excerpts = [e for group in supports.get(s, {}).values() for e in group]
        if not excerpts:
            continue
        dates = [items[n].get('date') or '' for n in sorted(cites) if n in items]
        urls = [items[n].get('url') or '' for n in sorted(cites) if n in items]
        for req in unmet(sentence, excerpts, key, dates=dates, urls=urls):
            kind, label, _ = req
            if kind == 'figure':
                what = f'the figure {label}'
            elif kind == 'name':
                what = f'the name "{label}"'
            elif kind == 'qualifier':
                what = f'the word "{label}"'
            else:
                what = f'the phrase "{label}"'
            problems.append(f'{name} S{s} "{sentence[:70]}": {what} is in none of its support excerpts '
                            f'({", ".join(f"[{n}]" for n in sorted(cites))}): the cited item must state it, or the sentence must drop it')
    return problems


def idle_citation_warnings(key, summaries, items, fields):
    """2026-10-28 (the 27 wrong audit verdicts: about 7 were a sentence citing an item that states none of its claim, e.g. Food
    Lion's meal counts on an EPA page, Safer Foundation's client figures on the wrong report; support_problems passes because another
    cited item's excerpt carries the figure): a warning for each cited item of a sentence of two or more citations whose own support
    excerpts carry none of the sentence's figures, names or qualifiers. A warning while its precision is measured."""
    by_s = {s: (name, sentence, cites) for s, name, sentence, cites in numbered_sentences(summaries)}
    supports = {}
    for line in fields.get('support', []):
        m = SUPPORT_LINE.match(line.strip())
        if m:
            supports.setdefault(int(m.group(1)), {}).setdefault(int(m.group(2)), []).append(m.group(3))
    out = []
    for s, (name, sentence, cites) in sorted(by_s.items()):
        if len(cites) < 2:
            continue
        needed = requirements(sentence, key)
        if not needed:
            continue
        for n in sorted(cites):
            excerpts = supports.get(s, {}).get(n)
            if not excerpts or n not in items:
                continue
            item = items[n]
            if len(unmet(sentence, excerpts, key, dates=[item.get('date') or ''], urls=[item.get('url') or ''])) == len(needed):
                out.append(f'{name} S{s} cites [{n}], whose excerpts state none of its figures, names or qualifiers: the item may not state '
                           f'the claim (drop the citation, or cite the item that states it)')
    return out


# (f) 2026-10-27 (9.128.2, the coordinator after review batch 1: seven of thirteen re-records held). A review page's figures
# and a theme's reviews must be enough to ask for: the rating, the recommend and CEO figures and the category ratings cite a
# page whose text states REVIEW_FLOOR or more reviews and is not a search, filtered, single-review or one-place page; a
# complaint or praise theme cites two or more distinct reviews (item texts; the same review printed on two country pages
# counts once). A thin page is refused: the writer then records the rating as unknown (`rate=-`) or cites a main page.
REVIEW_FLOOR = 10
REVIEW_WORDS = (r'\w*(?:review|avis|bewertung|erfahrung|evaluation|évaluation|evaluaci|reseña|opinion|recension|recensio|rating|'
                r'anmeldelse|avaliaç|opinie)\w*')   # stems, so compounds count: 62 Arbeitgeberbewertungen, 37 Erfahrungsberichte
COUNT_BY_WORD = re.compile(r'(?<![\d.,])' + evidence_meta.NUMBER + r'\+?\s*' + REVIEW_WORDS + r'\b', re.I)   # 65 Bewertungen, 18 avis, 110reviews, Score62 Bewertungen
COUNT_BY_RATING = re.compile(r'(?:\bRating\s+\d[\d.,]*\s*\(\s*' + evidence_meta.NUMBER + r'\s*\)|\bTotal Ratings?\s+'
                             + evidence_meta.NUMBER + r')', re.I)   # kununu: Rating 3.7 (183); Comparably: Total Rating 628
SEARCH_WORD = re.compile(r'search|filter', re.I)
JOBS_WORD = re.compile(r'\bjobs?\b', re.I)
JOBS_PATH = re.compile(r'/jobs?(?:[/?#]|$)', re.I)


def stated_reviews(text):
    """The review count a page's text states (9.128.2): evidence_meta.review_count's English forms first; else the largest count
    the page states in another language's words (COUNT_BY_WORD, COUNT_BY_RATING). None when it states none."""
    text = evidence_meta.plain_numbers(text or '')
    count = evidence_meta.review_count(text)
    if count is not None:
        return count
    found = []
    for rx in (COUNT_BY_WORD, COUNT_BY_RATING):
        for m in rx.finditer(text):
            try:
                found.append(evidence_meta._number(next(g for g in m.groups() if g)))
            except ValueError:
                continue
    found = [c for c in found if 0 < c < 5_000_000]
    return max(found) if found else None


def narrow_page(item):
    """A search, filtered, single-review, one-place or jobs page: never the employer's own page of reviews (9.128.2)."""
    url = item.get('url') or ''
    head = (item.get('text') or '').split(' — ')[0]
    return bool(item.get('review_kind') in evidence_meta.NARROW_KINDS or nl.narrow_page(url) or SEARCH_WORD.search(url)
                or SEARCH_WORD.search(head) or JOBS_WORD.search(head) or JOBS_PATH.search(url))


GLASSDOOR_ID = re.compile(r'glassdoor\.[a-z.]+/.*?(?:-E|_IE)(\d+)[._]', re.I)


def glassdoor_id_problems(fields, summaries, all_items):
    """2026-10-27 (rv-batch8: Hargrove's answer cited a namesake's Glassdoor page, employer id E23122, beside its own E855027): the
    Glassdoor items an answer cites must all be one Glassdoor employer (the id in the page's address, -E123 or _IE123). Measured on the
    400 latest hand answers: 3 cite two ids (Weston Public Schools cited a "Palo Alto Staffing" profile; CHU de Lille and Parkhill each
    cite two profiles of themselves under two names, whose numbers differ). python/experiments/mechanical_checks_2026_10_27/scan.py."""
    text = '\n'.join(' '.join(values) for values in fields.values()) + '\n' + '\n'.join(summaries.values())
    cited = {int(n) for pair in re.findall(r'@(\d+)|\[(\d+)\]', text) for n in pair if n}
    ids = {}
    for n in sorted(cited):
        m = GLASSDOOR_ID.search(str((all_items.get(n) or {}).get('url') or ''))
        if m:
            ids.setdefault(m.group(1), []).append(n)
    if len(ids) < 2:
        return []
    named = '; '.join(f"E{gid}: items {', '.join(str(n) for n in ns)}" for gid, ns in sorted(ids.items()))
    return [f'qol: the cited Glassdoor items are {len(ids)} different Glassdoor employers ({named}): cite only the page of this employer '
            f'(the one whose name and place match; if two pages are the employer under two names, the one with more reviews), and set a '
            f"namesake's page aside in considered: or notme"]


QOL_NUMBER_KEYS = ('rate', 'rec', 'ceo', 'wlbr', 'payr', 'secr', 'mgmtr', 'cultr', 'carr')


def plain_number_text(text) -> str:
    """An item's text for finding a stated number: markdown escapes gone (3\\.5) and a split decimal joined (4 .1)."""
    t = ' '.join(str(text or '').replace('\\', '').split())
    return re.sub(r'(\d) \.(\d)', r'\1.\2', t)


def qol_number_problems(fields, all_items):
    """2026-10-27 (rv-batch8: Boldr's answer gave five sub-ratings its cited Glassdoor page did not state, "Sign in to unlock all
    ratings"): each review number on the qol: line (rate, rec, ceo and the sub-ratings) is stated by its source item: nsrc for rate, rec
    and ceo; subsrc, else nsrc, for a sub-rating. Measured on the 400 latest hand answers (340 with review numbers): 8 state a number
    their source does not (Thrivent rec 65 and ceo 73, Array Technologies ceo 48 where the page says 47, Livefront wlbr 4.0, ...),
    7 of them errors (python/experiments/mechanical_checks_2026_10_27/scan.py --numbers)."""
    line = ' '.join(fields.get('qol', []))
    vals = dict(re.findall(r'\b([a-z]+)=([0-9.]+)\b', line))
    nsrc, subsrc = vals.get('nsrc'), vals.get('subsrc')
    out = []
    for key in QOL_NUMBER_KEYS:
        if key not in vals:
            continue
        src = nsrc if key in ('rate', 'rec', 'ceo') else (subsrc or nsrc)
        try:
            n = int(float(src)) if src else None
        except ValueError:
            n = None
        if n is None or n not in all_items:
            continue
        text = plain_number_text(all_items[n].get('text'))
        value = vals[key]
        forms = {value, value.replace('.', ',')} | ({value + '%', value + ' %', value + ' percent'} if key in ('rec', 'ceo') else set())
        if not any(re.search(r'(?<![\d.,])' + re.escape(form) + r'(?!\d)', text) for form in forms):
            out.append(f'qol: {key}={value} is not stated by its source item [{n}]: copy the figure the page states, cite the page that '
                       f'states it ({"subsrc" if key not in ("rate", "rec", "ceo") else "nsrc"}=N), or leave {key} out')
    return out


def medal_figure_warnings(fields, all_items):
    """2026-10-27 (the owner's fairness goal: "the medals match the evidence"): a medal's fact (medal=LEVEL@ITEM"fact", in the writer's
    words by design) whose figure its item does not state, a year matching the item's date aside. A warning, never a refusal: on the
    400 latest answers it named 47 of 805 medal citations (5.8%), most of them fair restatements (a rounded "$38.5 million", "ninth" for
    "number 9", a derived "17 points"); the checkers and the reviewer read the warning (experiments/mechanical_checks_2026_10_27/
    medal_fairness.py, the fairness measure)."""
    out = []
    medals = ' '.join(fields.get('medals', []))
    for medal, level, n, fact in re.findall(r'([a-z_]+)=([a-z_0-9]+)@(\d+)"([^"]*)"', medals):
        item = all_items.get(int(n))
        if not item:
            continue
        text = re.sub(r'(?<=\d)[,\s](?=\d{3}\b)', '', ' '.join(plain_number_text(item.get('text')).lower().split()))
        for fig in re.findall(r'\d[\d,]*(?:\.\d+)?', fact):
            plain = fig.replace(',', '')
            if re.fullmatch(r'(19|20)\d\d', plain) and plain in str(item.get('date') or ''):
                continue
            if len(plain) >= 2 and not re.search(r'(?<![\d.])' + re.escape(plain) + r'(?![\d])', text):
                out.append(f'medals: {medal}={level}@{n}: the figure {fig} in its fact is not stated by item [{n}] as printed: check that the '
                           f'item states it (a rounding or a ranking word is fine; a figure from another item or a sum is not)')
                break
    return out


def review_number_problems(qol, sources, all_items, numbers):
    """9.128.2: the rating, the recommend and CEO figures, the category ratings and the sub-ratings page each cite an item that
    states REVIEW_FLOOR or more reviews and is a main page. qol: the rubric's qualityOfLife (review_numbers_source,
    sub_ratings_source and the numbers); sources: where each question's item was cited; numbers: the numeric questions."""
    given = [q for q in numbers if isinstance(qol.get(q), (int, float))]
    if not given:
        return []
    nsrc = qol.get('review_numbers_source')
    if not isinstance(nsrc, int):
        return [f'qol: {", ".join(given)} stated with no review page: cite the employer\'s main review page as nsrc=N (it must state '
                f'{REVIEW_FLOOR} or more reviews), or write rate=- and leave the numbers out (9.128.2)']
    cites = [('nsrc', nsrc)]
    cites += [(q, sources[q]) for q in given if isinstance(sources.get(q), int) and sources[q] != nsrc]
    sub = qol.get('sub_ratings_source')
    if isinstance(sub, int) and sub != nsrc:
        cites.append(('subsrc', sub))
    out = []
    for what, n in cites:
        item = all_items.get(n)
        if item is None:
            continue   # build names an item that isn't in the evidence
        count = stated_reviews(item.get('text'))
        if narrow_page(item):
            why = 'is a search, filtered, single-review, one-place or jobs page'
        elif count is not None and count < REVIEW_FLOOR:   # narrowed (9.128.2): a page stating no count is not refused (16.7% of
            why = f'states {count} reviews'                  # a 30-page sample of them stated 10 or more)
        else:
            continue
        out.append(f'qol: {what}=[{n}] {why}; its numbers need a main page stating {REVIEW_FLOOR} or more reviews (9.128.2): cite such a '
                   f'page, or write rate=- and leave the numbers out')
    return out


def review_text(item):
    """An item's review text for the distinct-review count (9.128.2): its body, lower-cased, without the head line (the title and
    the page's address, which differ between country pages) and without punctuation."""
    body = (item.get('text') or '').split(' — ', 1)[-1]
    return ' '.join(re.findall(r'\w+', body.lower()))


def theme_problems(qol, all_items):
    """9.128.2: each complaint or praise theme cites two or more distinct reviews: distinct review texts (review_text), so one
    review cited twice, or printed on two pages with the same text, counts once."""
    out = []
    for key_, label in (('complaint_themes', 'complaint'), ('praise_themes', 'praise')):
        cites = {}
        for theme in qol.get(key_) or []:
            cites.setdefault(theme.get('item'), set()).add(theme.get('source'))
        for name, ns in cites.items():
            texts = {review_text(all_items[n]) for n in ns if isinstance(n, int) and n in all_items}
            if len(texts) < 2:
                out.append(f'qol {label} theme {name}: rests on {len(texts)} distinct review{"" if len(texts) == 1 else "s"}; a theme '
                           f'needs two or more, each its own review (9.128.2): cite a second review of it, or drop the theme')
    return out


# 2026-10-27 (rv-batch11: 31 of 52 v5 answers reasked; the commonest findings were levels its own summary or legal level contradict,
# most of them a level left to its default: status no_issue beside a legal matter, layoffs none_found beside reported layoffs):
# the answer's levels agree with its own summaries and its legal level. Measured before adoption (mechanical_checks_2026_10_27/scan).
LEGAL_ON = ('minor', 'moderate', 'serious', 'severe')
NEGATED = re.compile(r"\b(no|not|never|without|none|nor)\b", re.I)   # anywhere in the sentence before the sign ("found no lawsuit ... or layoff")
SUMMARY_SIGNS = {
    # 2026-10-28 (au-batch4, University of Maryland Global Campus: "eliminated 43 positions"): eliminations, job losses, reductions in
    # force and redundancies too
    'lay': (re.compile(r'\b(lay(?:s|ing)? off|laid off|layoffs?|WARN notices?|job cuts|job losses|cut \d[\d,]* (?:jobs|positions|staff)|'
                       r'eliminat\w* (?:about |some |nearly |more than )?\d[\d,]* (?:jobs|positions|roles)|(?:jobs|positions|roles) (?:were |are |will be )?eliminated|'
                       r'reductions? in force|workforce reductions?|redundanc(?:y|ies))\b', re.I),
            ('none_found',), 'layoffs'),
    'fin': (re.compile(r'\b(deficit|operating loss|net loss|lost \$[\d.,]+|bankrupt\w*|insolven\w*|financial (?:distress|trouble))\b', re.I),
            ('stable',), 'financial_health'),
}
LABOUR_SIGN = re.compile(r"\b((?:labou?r|trade|workers'?|nurses'?|teachers'?|staff) unions?|unioni[sz]ed|collective bargaining|went on strike|strikes? (?:by|at|over)|walkouts?)\b", re.I)


def _tokens(lines):
    out = {}
    for line in lines:
        for name, value, n in re.findall(r'\b([a-z_]+)=([a-z_0-9.+-]+)(?:@([\d,]+))?', line):
            out.setdefault(name, (value, [int(x) for x in (n or '').split(',') if x.isdigit()]))
    return out


def _signal(pattern, text):
    for sentence in re.split(r'(?<=[.!?])\s+', text or ''):
        m = pattern.search(sentence)
        if m and not NEGATED.search(sentence[:m.start()]):
            return sentence.strip()
    return None


def consistency_problems(fields, summaries, employer=''):
    audit = _tokens(fields.get('audit', []))
    x = _tokens(fields.get('x', []))
    text = ' '.join(summaries.get(name, '') for name in ('audit', 'impact', 'qol'))
    out = []
    legal = audit.get('legal')
    if legal and legal[0] in LEGAL_ON:
        status = audit.get('status')
        if not status or status[0] == 'no_issue':
            out.append(f'audit: legal={legal[0]} needs its status: give status=LEVEL@ITEM for the same matter (alleged_or_pending, settled, '
                       f'ruled_against_or_penalised, criminal_conviction), never no_issue beside a legal matter; a matter closed or '
                       f'terminated with no outcome stated is alleged_or_pending (the allegation stands unproven)')
    for tag, (pattern, defaults, name) in SUMMARY_SIGNS.items():
        given = audit.get(tag)
        # layoffs: a given none_found beside reported layoffs is a contradiction; financial health: only a level left at its default
        # (a stable chosen beside one year's net loss is the writer's weighing, not an omission)
        if given is None or (tag == 'lay' and given[0] in defaults):
            sentence = _signal(pattern, text)
            if sentence:
                out.append(f'audit: {name} is {given[0] if given else "left at its default " + defaults[0]}, but a summary sentence reports it: '
                           f'"{sentence[:90]}": set {tag}=LEVEL@ITEM from that item, or change the sentence')
    lab = x.get('labour_relations')
    if lab and lab[0] == 'none_shown':
        # 2026-10-30 (alphabet workers union, two writer attempts failed): the employer's own name is not a union claim about its staff
        own = re.split(r'\s*[,(]', employer or '')[0].strip()
        sentence = _signal(LABOUR_SIGN, re.sub(re.escape(own), ' ', text, flags=re.I) if len(own) >= 4 else text)
        if sentence:
            out.append(f'x: labour_relations is none_shown, but a summary sentence names a union or a strike: "{sentence[:90]}": give the level '
                       f'that item settles')
    return out


# 2026-10-28 (au-batch2: 7 of the 10 wrong answers of today's releases): a scorecard question left at its default with no source while an item
# the answer itself cites states the opposite, in a passage that names the employer: layoffs none_found beside "682 employees laid off"
# (Bayada, Presbyterian, Forvia Hella, Roku), regulatory_enforcement none_found beside OSHA penalties (Hannaford), financial_health stable
# beside an operating loss (Wulff Works), and harm_to_people_served none_found beside a grave matter (Centre hospitalier de Luneville). A
# level the writer chose and cited (even none_found@N) is the writer's weighing and is not checked here.
ITEM_SIGNS = {
    'layoffs': (SUMMARY_SIGNS['lay'][0], ('none_found',), 'lay'),
    'regulatory_enforcement': (re.compile(r"\b(OSHA (?:citations?|cited|penalt\w+|fines?|fined)|civil (?:money )?penalt(?:y|ies)|consent (?:order|decree)|"
                                          r"(?:was|were) fined|fined (?:by|\$|€|£)|penalt(?:y|ies) of (?:\$|€|£|US\$)|EPA (?:penalt\w+|fines?|settlement))\b", re.I),
                               ('none_found',), 'enf'),
    # not "Federal and Bankruptcy Court PACER Dockets", PacerMonitor's boilerplate on every case page (Horace Mann)
    'financial_health': (re.compile(r'\b(deficit|operating loss|net loss|lost \$[\d.,]+|bankrupt\w*(?! court)|insolven\w*|financial (?:distress|trouble))\b', re.I),
                         ('stable',), 'fin'),
    # 2026-10-29 (rv-batch32, Tyson Foods: a breach item, recall items and a settled wage class action, all cited, beside the three
    # levels left at their defaults): the same warning for data breaches, product health and worker protection
    'data_breaches': (re.compile(r'\b(data breach\w*|cyber ?attack\w*|ransomware|security incident|(?:personal|customer|patient) (?:data|information) '
                                 r'(?:was|were) (?:exposed|stolen|accessed|compromised)|unauthori[sz]ed access)\b', re.I), ('none_found',), 'breach'),
    # a product's recall, not the verb ("you may recall") nor a laid-off employee's recall (Mozilla, New Milford, 2026-10-29 measure)
    'product_service_health': (re.compile(r'\b((?:product|voluntary|nationwide|class [I1]+|food|meat|vehicle|device) recalls?|'
                                          r'(?:issued|announced|expanded|initiated) (?:a |an )?(?:voluntary )?recall|recall(?:s|ed)? (?:of )?(?:\d[\d,.]* )?'
                                          r'(?:pounds|lbs|units|vehicles|products|devices|packages)|FDA warning letter|(?:USDA|FSIS) (?:recall|public health alert)|'
                                          r'contaminat\w+ (?:products?|food|meat)|defective (?:products?|devices?))\b', re.I), ('normal',), 'prod'),
    'worker_protection': (re.compile(r"\b((?:wage|overtime|wage[- ]and[- ]hour|FLSA|unpaid wages?) (?:class action|lawsuit|suit|settlement|claims?)|"
                                     r"back wages|Wage and Hour Division|misclassif\w+ (?:workers|employees|drivers))\b", re.I), ('none_found',), 'workers'),
}


# a match that is not a report of the thing (measured on 25 matches in released answers, 2026-10-28: about half were these)
NOT_A_REPORT_BEFORE = re.compile(r"\b(?:no|not|none|without|never|avoid\w*|does not|did not|doesn't|didn't|zero)\b[^.]{0,40}$", re.I)
NOT_A_REPORT_AFTER = re.compile(r'^[^.]{0,6}(?::\s*none|\s+policies|\s+(?:and )?terminations\b)|^[^.]{0,40}\bthe (?:year|quarter) before\b', re.I)


def cited_item_warnings(key, rubric, sources, summaries, items):
    """Warnings for each defaulted level (no source) that an item the answer cites contradicts near the employer's name (2026-10-28: a
    warning, not a refusal: on 25 matches in released answers about half were real, the rest negations, page menus, a prior year's
    loss or another company's matter; the verifier and the reviewer settle each). The grave-matter harm rule is cited_item_contradictions."""
    audit, src = rubric.get('audit') or {}, (sources or {}).get('audit') or {}
    cited = set()
    for text in (summaries or {}).values():
        cited |= cited_items(text or '')
    for part in (sources or {}).values():
        for v in (part or {}).values():
            for n in (v if isinstance(v, (list, tuple)) else [v]):
                if isinstance(n, int):
                    cited.add(n)
    out = []
    for question, (pattern, defaults, tag) in ITEM_SIGNS.items():
        if audit.get(question) not in defaults or src.get(question) not in (None, 0, ''):
            continue
        for n in sorted(cited):
            text = plain_number_text((items.get(n) or {}).get('text'))
            for m in pattern.finditer(text):
                window = text[max(0, m.start() - 300): m.end() + 300]
                if NOT_A_REPORT_BEFORE.search(text[max(0, m.start() - 60): m.start()]) or NOT_A_REPORT_AFTER.search(text[m.end(): m.end() + 60]):
                    continue
                if names_employer_phrase(key, window):
                    span = text[max(0, m.start() - 60): m.end() + 60].strip()
                    out.append(f'audit: {question} is left at its default {audit.get(question)}, but item [{n}], which the answer cites, '
                               f'may state it: "...{span}...": if it is this employer\'s, set {tag}=LEVEL@{n} from it')
                    break
            else:
                continue
            break
    return out


def cited_item_contradictions(key, rubric, sources, summaries, items):
    """2026-10-28 (au-batch2, Centre hospitalier de Luneville): harm_to_people_served none_found beside a grave matter is refused."""
    audit, impact, out = rubric.get('audit') or {}, rubric.get('impact') or {}, []
    if audit.get('allegation_gravity') == 'grave' and impact.get('harm_to_people_served') in (None, 'none_found'):
        out.append('impact: harm_to_people_served is none_found beside a grave matter (grav=grave): a death or abuse tied to the employer '
                   'sets its harm level: give harm=LEVEL@ITEM from the grave matter\'s item (isolated, serious or systemic)')
    return out


# 2026-10-27 (rv-batch11's commonest reask finding): a size resting on an aggregator's headcount (LinkedIn, Revelio, ZoomInfo, a job
# board's band) while the employer's own or an official page states employees. A warning, never a refusal: measured on the 400 latest
# answers it named 31, about half of them own pages counting someone else's employees (experiments/mechanical_checks_2026_10_27/scan.py
# --aggregator); the writer, the verifier and the reviewer read it.
SIZE_AGGREGATORS = ('linkedin.', 'revelio', 'zoominfo.', 'rocketreach.', 'leadiq.', 'apollo.io', 'signalhire.', 'growjo.', 'owler.',
                    'craft.co', 'theorg.', 'datanyze.', 'lusha.', 'dnb.com', 'cbinsights.', 'tracxn.', 'crunchbase.', 'pitchbook.',
                    'zippia.', 'glassdoor.', 'indeed.', 'comparably.', 'builtin.')


def size_aggregator_warnings(fields, items, own_base: str = '') -> list:
    import evidence_meta
    cited = _size_items(fields)
    if not cited:
        return []
    n = cited[0]
    host = str((items.get(n) or {}).get('domain') or '').lower()
    if not any(a in host for a in SIZE_AGGREGATORS):
        return []
    for m, x in items.items():
        h = str(x.get('domain') or '').lower().removeprefix('www.')
        if m == n or 'propublica' in h or any(a in h for a in SIZE_AGGREGATORS):
            continue
        if not (evidence_meta.official(h) or (own_base and (h == own_base or h.endswith('.' + own_base)))):
            continue
        if re.search(r'\b\d[\d,]{1,7}\+?\s+(?:full[- ]time\s+)?(?:employees|staff|team members|colleagues|workers)\b', plain_number_text(x.get('text')), re.I):
            return [f'size: the size line cites [{n}] ({host}), an aggregator\'s headcount, while [{m}] ({h}) states employees: use the '
                    f'employer\'s own or the official count when it is its own headcount (scoringGuide: the largest own-staff figure)']
    return []
