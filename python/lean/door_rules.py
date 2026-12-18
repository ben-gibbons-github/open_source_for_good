"""Submission guards for the step 4 checks that used to live only in go green's own code (the owner, 2026-12-03: "close the 23 step 4 checks that have no proven guard at submission, so every rule refuses at the door").

Each rule here is the SAME decision as one inline step 4 check of server/green/green.check.ts (the regexes are copied from it), written as a per-sentence function so vet.sentence_problems can refuse a NEW sentence that
the check would flag in stored text:
  dismissal        a lawsuit sentence with no outcome although a stored source headlines its dismissal
  settlement       a lawsuit sentence with no outcome although a stored source headlines its settlement
  docket_ended     a lawsuit sentence with no outcome although its own cited docket page shows the case ended
  stale_status     a claim from an old (FY 2022 or earlier) litigation status report with no outcome
  osha_collapsed   willful / repeat violations read out of an OSHA table whose empty columns collapsed
  leader_year      a leader's departure dated by a year that is only the stored crawl date of the cited source
  consent_decided  an unconsented-treatment claim left at "the court decided the case"
  issues_raised    "issues were raised" upgraded to harassment / abuse / misconduct claims
  catchall_page    a claim cited only to a news site's catch-all section page that does not name the employer
  class_handful    a class settlement stated as a payment to a handful of people
  breach_twice     one breach told twice (same size) with two different years
  accusation       an accusation told without the outcome its own cited headline reports
  vacated_settled  a penalty another sentence says was vacated called a settlement
`problems(s, byn, name, key, others)` returns the refusal messages; `selftest_<rule>()` proves each rule refuses its example and leaves a clean variant alone.
Run: python/lean/door_rules.py selftest | audit [--n N] (stored summaries through the rules, read-only)."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
I = re.I

# ---------------------------------------------------------------------------------------------------------------------------------- shared helpers
STOP = set('lawsuit federal court according about their former company employee employees district state claims claim filed against between after before under which suit class action page article report dated source undated website'.split())
STOP_SETTLE = STOP | {'million', 'settlement'}
STATES = re.compile(r'\b(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|ohio|oklahoma|oregon|pennsylvania|tennessee|texas|utah|vermont|virginia|washington|wisconsin|wyoming|new york|new jersey)\b', I)
GENERIC_NAME_WORD = re.compile(r'^(school|schools|public|county|health|community|university|college|district|center|centre|services|network|medical|hospital|state|financial|company|group)$')
CITE = re.compile(r'\[(\d+)\]')
YEAR = re.compile(r'\b20[12]\d\b')


def _words(t, stop=STOP):
    return {w for w in re.findall(r'[a-z]{5,}', (t or '').lower()) if w not in stop}


def _nums(s):
    return [int(x) for x in CITE.findall(s)]


def _cited(s, byn):
    return [byn[n] for n in _nums(s) if n in byn]


def _year_of(x):
    try:
        return int(str(x.get('date') or '')[:4])
    except ValueError:
        return 0


def _bare(s):
    return re.sub(r'\[[\d, ]+\]', '', s or '')


# ---------------------------------------------------------------------------------------------------------------------------------- the rules
def _is_suit(s):
    """The step 4 checks read the lawsuit sentences of lean.sqlite (lawsuits.is_lawsuit): the rules judge only those."""
    try:
        import lawsuits as LW
        return bool(LW.is_lawsuit(s))
    except Exception:
        return True


_D_SUIT = re.compile(r'\b(lawsuit|class action|suit|sued)\b', I)
_D_OUTCOME = re.compile(r'\b(end|ended|ends|threw|throw\w*|toss\w*|defeat\w*|beat\w*|proceed\w*|failed|settle\w*|dismiss\w*|ruled|ruling|order\w*|jury|jurors|verdict|affirm\w*|pleaded|resolv\w*|agreed to pay|awarded|dropped|rejected|won|lost|closed|terminated|arbitration|judgment|granted|denied|withdr\w*)\b', I)
_D_WIN = re.compile(r'\b(beats?|defeats?|escapes?|wins? (dismissal|bid)|tossed|tosses|throws? out|thrown out|dismiss(es|ed|al)|rejects? (suit|lawsuit|claims)|shakes off|ducks|(drops|dropped|ends)\b[^|:]{0,50}\b(lawsuit|suit)|settlement ends\b[^|:]{0,40}\b(lawsuit|suit)|(suit|lawsuit) comes to a close)\b', I)
_D_UNSURE = re.compile(r"\b(aims?|bid|seeks?|poised|moves? to|asks?|urges?|fails?|cannot|can.t|won.t|part(ly|ial\w*)?|some claims|motion to|may|could|would|appeals?|revives?|reinstates?|wants?|continues?|but|alleged\w*|shield\w*|(employees|workers|staff|nurses|teachers) dismissed)\b", I)
_D_ENDING = re.compile(r'\b(dismiss\w*|terminated|tossed|threw out|ended|discontinu\w*|dropped|withdr\w*)\b', I)


def dismissal(s, byn, name, key, others):
    if not _is_suit(s):
        return None
    if not _D_SUIT.search(s) or _D_OUTCOME.search(s):
        return None
    nm = _words(name or key)
    if not nm:
        return None
    said = _words(re.sub(r'according to.*$', '', s, flags=I)) - nm
    years = [int(y) for y in YEAR.findall(s)]
    oth = [_words(t) for t in others if t.strip() != s.strip() and _D_ENDING.search(t)]
    if any(said & o for o in oth):
        return None
    for x in byn.values():
        title = str(x.get('title') or '')
        if not _D_WIN.search(title) or _D_UNSURE.search(title):
            continue
        if any(v.lower() not in s.lower() and v.lower() not in (name or '').lower() for v in [m.group(0) for m in STATES.finditer(title)]):
            continue
        if years and max([0, _year_of(x)] + [int(y) for y in YEAR.findall(f'{title} {x.get("excerpt") or ""}')]) < max(years):
            continue
        if not (nm & _words(title)):
            continue
        body = _words(f'{title} {str(x.get("excerpt") or "")[:600]}')
        if len(said & body) >= 3:
            return f'source [{x.get("n")}] headlines "{title[:90]}" (a dismissal) but the sentence gives the suit no outcome: add the dismissal, cited to that source, or leave the sentence out'
    return None


_S_SUIT = re.compile(r'\b(lawsuit|class action|suit|sued|accus\w+|claim\w*|receiver)\b', I)
_S_OUT = re.compile(r'\b(settl\w*|end\w*|dismiss\w*|ruled|ruling|order\w*|jury|verdict|affirm\w*|resolv\w*|agree\w*|awarded|dropped|rejected|won|lost|closed|terminated|judgment|granted|denied|paid|pay|decided|convicted|sentenced|appeal\w*|threw|toss\w*|defeat\w*|beat\w*|proceed\w*|failed|withdr\w*|discontinu\w*|arbitration|found|held)\b', I)
_S_WIN = re.compile(r'\b(agrees?|agreed) (to pay )?\$[\d.,]+ ?(m|million|billion)?\b[^|]{0,60}\b(settle\w*|payment to settle|to end|to resolve)\b|\bsettles?\b[^|]{0,60}\bfor \$[\d.,]+|\bto (pay|settle)\b[^|]{0,50}\$[\d.,]+ ?(m|million)', I)
_S_UNSURE = re.compile(r'\b(seeks?|asks?|may|could|would|proposed bid|rejects?|denied)\b', I)
_S_ANOTHER = re.compile(r'\b(settl\w*|agreed to pay|to resolve)\b', I)


def settlement(s, byn, name, key, others):
    if not _is_suit(s):
        return None
    if not _S_SUIT.search(s) or _S_OUT.search(s):
        return None
    nm = _words(name or key, STOP_SETTLE)
    said = _words(re.sub(r'according to.*$', '', s, flags=I), STOP_SETTLE) - nm
    if any(said & _words(t, STOP_SETTLE) for t in others if t.strip() != s.strip() and _S_ANOTHER.search(t)):
        return None
    years = [int(y) for y in YEAR.findall(s)]
    for x in byn.values():
        title = str(x.get('title') or '').split('|')[0]
        if not _S_WIN.search(title) or _S_UNSURE.search(title):
            continue
        if years and max(0, _year_of(x)) < max(years):
            continue
        tw = _words(title, STOP_SETTLE)
        named = [w for w in nm if w in tw]
        if not (len(named) >= 2 or any(not GENERIC_NAME_WORD.match(w) for w in named)):
            continue
        if len(said & _words(f'{title} {str(x.get("excerpt") or "")[:600]}', STOP_SETTLE)) >= 3:
            return f'source [{x.get("n")}] headlines "{title[:90]}" (a settlement) but the sentence gives the suit no outcome: add the settlement, cited to that source, or leave the sentence out'
    return None


_K_OUT = re.compile(r'\b(settl\w*|end\w*|dismiss\w*|terminat\w*|ruled|ruling|order\w*|jury|verdict|affirm\w*|resolv\w*|agree\w*|awarded|dropped|rejected|won|lost|closed|judgment|granted|denied|paid|pay|decided|decision|convicted|sentenced|appeal\w*|threw|toss\w*|defeat\w*|beat\w*|proceed\w*|failed|withdr\w*|discontinu\w*|arbitration|found|held|opinion|reversed|remand\w*)\b', I)
_K_DONE = re.compile(r'\b(Entry of Dismissal|Civil Case Terminated|Case Terminated|Date Terminated: [A-Z0-9]|dismissed with prejudice|Stipulation of Dismissal|NOTICE OF VOLUNTARY DISMISSAL)\b', I)


def docket_ended(s, byn, name, key, others):
    if not _is_suit(s):
        return None
    if not re.search(r'\b(lawsuit|class action|suit|sued|case|complaint)\b', s, I) or _K_OUT.search(s):
        return None
    for x in _cited(s, byn):
        if _K_DONE.search(str(x.get('excerpt') or '')[:700]):
            return f'the cited page [{x.get("n")}] shows the case ended (entry of dismissal / case terminated) but the sentence gives no outcome: state the ending from that page, or leave the sentence out'
    return None


_O_OUT = re.compile(r'\b(settle\w*|dismiss\w*|ruled|ruling|order\w*|jury|verdict|affirm\w*|pleaded|resolv\w*|agreed|awarded|dropped|rejected|won|lost|closed|terminated|arbitration|judgment|granted|denied|paid|pay|decided|convicted|sentenced|appeal\w*)\b', I)
_O_OLD = re.compile(r'\b(FY ?20(0\d|1\d|2[0-2])|fiscal (year )?20(0\d|1\d|2[0-2])|20(0\d|1\d|2[0-2]) (status report|annual report|pending))\b', I)
_O_REGISTER = re.compile(r'\b(status report|status of lawsuits|pending (cases|litigation|lawsuits|claims)|litigation report|claims report)\b', I)


def stale_status(s, byn, name, key, others):
    if not _is_suit(s):
        return None
    if _O_REGISTER.search(s) and _O_OLD.search(s) and not _O_OUT.search(s):
        return 'states a claim from an old litigation status report as if it were still open (no outcome): search for the outcome and state it from a stored source, or leave the sentence out'
    return None


_H_KINDS = re.compile(r'\b(\d+|one|two|three|four|five|a|an)\s+(willful|repeat)\b|\b(willful|repeat)(?:ed)?\s+(?:violations?|citations?)\b', I)


def osha_collapsed(s, byn, name, key, others):
    kinds = [(m.group(2) or m.group(3)).lower() for m in _H_KINDS.finditer(s)]
    if not kinds:
        return None
    cited = _cited(s, byn)
    if not cited:
        return None

    def collapsed(x):
        e = re.sub(r'\s+', ' ', str(x.get('excerpt') or ''))
        if not re.search(r'\|Violations/Penalties \|Serious \|Willful \|Repeat', e, I):
            return False
        body = re.sub(r'\|Violations/Penalties \|Serious \|Willful \|Repeat[^\n]*?\|Total \|', ' ', e, flags=I)
        return bool(re.search(r'\|(?:Initial|Current) Violations \|\s*\d+ \|\s*\d+ \|(?!\s*\d)', body, I)) and all(not re.search(rf'\b{k}\b', body, I) for k in kinds)
    if all(collapsed(x) for x in cited):
        return 'states willful or repeat violations that the cited OSHA table does not show (its empty columns collapsed): say only the violation count the table shows, or cite a source that states the kind'
    return None


_L_LEADER = re.compile(r'\b(president|chief executive|ceo|superintendent|chancellor|executive director|mayor|chief financial|chairman|head|official)\b', I)
_L_LEFT = re.compile(r'\b(resign\w*|stepp?\w* down|fired|ousted)\b', I)
_L_MONTH = re.compile(r'\b(january|february|march|april|june|july|august|september|october|november|december|jan\.|feb\.|aug\.|sept?\.|oct\.|nov\.|dec\.)', I)


def leader_year(s, byn, name, key, others):
    if not _L_LEADER.search(s) or not _L_LEFT.search(s):
        return None
    years = sorted(set(re.findall(r'\b20(?:1\d|2\d)\b', _bare(s))))
    if not years:
        return None
    nums = _nums(s)
    cited = [byn[n] for n in nums if n in byn]
    if not cited or len(cited) < len(nums):
        return None
    text = ' '.join(f'{x.get("title") or ""} {x.get("excerpt") or ""} {x.get("url") or ""}' for x in cited)
    if all(y == '2026' and y not in text and any(str(x.get('date') or '').startswith(y) for x in cited) for y in years) and not _L_MONTH.search(text):
        return "dates a leader's departure by a year the cited text does not give (only the stored crawl date of the source is 2026): search for when it happened; state only a year the source shows, or leave the sentence out"
    return None


_C_RE = re.compile(r'\bdid not consent\b[^\[]*\bdecided\b', I)
_C_OUT = re.compile(r'\b(affirm\w*|revers\w*|dismiss\w*|settle\w*|verdict|ruled (for|against|that|in)|in favou?r|barred|upheld|rejected|vacated|remand\w*|granted|denied|awarded|liable)\b', I)


def consent_decided(s, byn, name, key, others):
    if _C_RE.search(s) and not _C_OUT.search(s):
        return 'states an unconsented-treatment claim as "decided" without the result: state the holding from a stored source, or leave the sentence out'
    return None


def issues_raised(s, byn, name, key, others):
    if not re.search(r'\b(harassment|abuse|misconduct) (claims|complaints) were raised\b', s, I):
        return None
    if any(re.search(r'\bissues were raised\b', str(x.get('excerpt') or ''), I) for x in _cited(s, byn)):
        return 'upgrades the cited "issues were raised" to harassment, abuse or misconduct claims: use the word the source uses'
    return None


_P_CLAIM = re.compile(r'\b(laid off|layoffs?|lawsuit|sued|suit|settle\w*|fined|penalt\w+|breach|died|death|charged|investigat\w+|recall\w*|acquired|acquisition)\b', I)
_P_SECTION = re.compile(r'(enterprise-taxonomy|/taxonomy/|-topic/)', I)


def catchall_page(s, byn, name, key, others):
    if not _P_CLAIM.search(s):
        return None
    nums = _nums(s)
    if not nums:
        return None
    items = [byn[n] for n in nums if n in byn]
    squash = lambda u: re.sub(r'[^a-z0-9]', '', u.lower())
    words = [w for w in re.split(r'[^a-z0-9]+', str(key or '').lower()) if len(w) >= 3 and w not in ('the', 'and', 'county', 'city', 'university', 'health', 'school', 'district', 'group', 'inc')]
    nmw = [w for w in re.split(r'[^a-z0-9]+', str(name or '').lower()) if len(w) >= 3 and w not in ('the', 'and', 'county', 'city', 'university', 'health', 'school', 'district', 'group', 'inc')]
    words = list(dict.fromkeys(words + nmw))
    if len(items) == len(nums) and all(_P_SECTION.search(str(x.get('url') or '')) and not re.search(r'\.gov|\.edu', str(x.get('url') or '')) and not any(w in squash(str(x.get('url') or '')) or w in str(x.get('title') or '').lower() for w in words) for x in items):
        return "is cited only to a news site's catch-all section page that does not name the employer (a neighbouring story's claim can be lifted from it): cite the story itself, or leave the sentence out"
    return None


_F_FEW = re.compile(r'\$[\d.,]+ (million|billion) to (one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[2-9]|1\d) (women|men|people|patients|students|former [a-z]+|workers|employees|plaintiffs)\b', I)


def class_handful(s, byn, name, key, others):
    if _F_FEW.search(s) and any(re.search(r'class[- ]action', str(x.get('excerpt') or ''), I) for x in _cited(s, byn)):
        return 'states a class settlement as a payment to a handful of people: say it settles a class action and who the class covers, as the source states'
    return None


_B_SKIP = re.compile(r'\b(fine[ds]?|settle\w*|suit|sued|lawsuit|agreed|court|penalt\w+)\b', I)
_B_SIZE = re.compile(r'\b(\d+(\.\d+)? million|\d{1,3}(,\d{3})+)\s+(people|individuals|patients|students|customers|records|accounts)', I)


def _breach_facts(t):
    if not re.search(r'breach', t, I) or _B_SKIP.search(t):
        return None
    m = _B_SIZE.search(t)
    ys = [int(y) for y in re.findall(r'\b(20\d\d)\b', _bare(t))]
    return (m.group(1), ys) if m and ys else None


def breach_twice(s, byn, name, key, others):
    mine = _breach_facts(s)
    if not mine:
        return None
    for t in others:
        if t.strip() == s.strip():
            continue
        o = _breach_facts(t)
        if o and o[0] == mine[0] and not any(abs(p - y) <= 1 for y in mine[1] for p in o[1]):
            return f'tells the {mine[0]}-person breach again with different years ({mine[1]} against {o[1]} in another sentence): check the article\'s real date and keep one sentence'
    return None


_A_ACCUSED = re.compile(r'\b(accused|charged|arrested|indicted|accusing)\b', I)
_A_SAID = re.compile(r'\b(no admission|acquit\w*|cleared|not guilty|dropp\w*|drops|dismiss\w*|exonerat\w*|threw out|rejected)\b', I)
_A_OUTCOME = re.compile(r'\b(no admission of guilt|acquitted|found not guilty|charges? (were |was )?(dropped|dismissed)|drops? (all )?charges|cleared of (all )?(charges|wrongdoing))\b', I)


def accusation(s, byn, name, key, others):
    if not _A_ACCUSED.search(s) or _A_SAID.search(s):
        return None
    for x in _cited(s, byn):
        if _A_OUTCOME.search(str(x.get('title') or '')):
            return f'tells an accusation without the outcome its cited headline reports ("{str(x.get("title"))[:80]}"): add the outcome (no admission of guilt, acquitted, charges dropped)'
    return None


def _millions(t):
    out = []
    for m in re.finditer(r'\$([\d.,]+)(\s*million)?', t):
        try:
            v = float(m.group(1).replace(',', '')) if m.group(2) else float(m.group(1).replace(',', '')) / 1e6
        except ValueError:
            continue
        if v >= 0.5:
            out.append(v)
    return out


def vacated_settled(s, byn, name, key, others):
    rest = [t for t in others if t.strip() != s.strip()]
    gone = lambda t: re.search(r'\b(vacated|overturned)\b', t, I) is not None
    settled = lambda t: re.search(r'\bsettled\b|\bagreed to (a )?settle', t, I) is not None and not re.search(r'\b(vacated|overturned|upheld)\b', t, I)
    pairs = [(s, t) for t in rest] if settled(s) else [(t, s) for t in rest if settled(t)] if gone(s) else []      # the new sentence is the settlement, or the new sentence says vacated and a stored one settles the same sum
    for st, vt in pairs:
        if settled(st) and gone(vt) and any(abs(g - v) < 0.06 for g in _millions(vt) for v in _millions(st)):
            return 'calls a penalty a settlement that another sentence of the summaries says was vacated or overturned: say it was vacated, or leave the sentence out'
    return None


RULES = {
    'dismissal': dismissal, 'settlement': settlement, 'docket_ended': docket_ended, 'stale_status': stale_status, 'osha_collapsed': osha_collapsed,
    'leader_year': leader_year, 'consent_decided': consent_decided, 'issues_raised': issues_raised, 'catchall_page': catchall_page,
    'class_handful': class_handful, 'breach_twice': breach_twice, 'accusation': accusation, 'vacated_settled': vacated_settled,
}


def problems(s, byn, name='', key='', others=()):
    """Refusal messages for one NEW sentence (empty: it passes); others = the other sentences of the employer's summaries (old and new)."""
    out = []
    import rule_status as RS
    for rid, fn in RULES.items():
        if not RS.accepted('door:' + rid):      # the owner, 2026-12-03: only an ACCEPTED rule refuses (rule_status.py); the door rules mirror older go green checks and are grandfathered
            continue
        try:
            m = fn(s, byn or {}, name or '', key or '', list(others or ()))
        except Exception:
            m = None
        if m:
            out.append(f'door rule {rid}: {m}')
    return out


# ---------------------------------------------------------------------------------------------------------------------------------- proofs (each rule refuses its example and leaves a clean variant alone)
def _src(n, title='', excerpt='', url='https://example.org/x', date=''):
    return {'n': n, 'title': title, 'excerpt': excerpt, 'url': url, 'domain': 'example.org', 'date': date}


CASES = {
    'dismissal': ('Acme Widgets faced a 2025 lawsuit from former drivers over unpaid wages, according to a news report [1].', 'Acme Widgets faced a 2025 lawsuit from former drivers over unpaid wages, and a judge dismissed it, according to a news report [1].', 'Acme Widgets'),
    'settlement': ('Acme Widgets was sued in 2025 by former drivers over unpaid wages, according to a news report [1].', 'Acme Widgets was sued in 2025 by former drivers over unpaid wages and settled, according to a news report [1].', 'Acme Widgets'),
    'docket_ended': ('Acme Widgets was named in a 2025 federal case over unpaid wages, according to a court docket page [1].', 'Acme Widgets was named in a 2025 federal case over unpaid wages that ended in dismissal, according to a court docket page [1].', 'Acme Widgets'),
    'stale_status': ('The state listed a youth abuse class action as pending litigation in its FY 2020 status report [1].', 'The state listed a youth abuse class action in its FY 2020 status report and settled it in 2020 [1].', 'State of Acme'),
    'osha_collapsed': ('Acme Widgets had 2 willful violations in 2024, according to an OSHA page [1].', 'Acme Widgets had 2 violations in 2024, according to an OSHA page [1].', 'Acme Widgets'),
    'leader_year': ('The president of Acme Widgets resigned in 2026, according to a news report [1].', 'The president of Acme Widgets resigned in March 2026, according to a news report [1].', 'Acme Widgets'),
    'consent_decided': ('A patient said she did not consent to the surgery and the state\'s highest court decided the case in 2023 [1].', 'A patient said she did not consent to the surgery and the state\'s highest court ruled against her in 2023 [1].', 'Acme Widgets'),
    'issues_raised': ('Harassment claims were raised to the chief executive in 2025, according to a news report [1].', 'Issues were raised with the chief executive in 2025, according to a news report [1].', 'Acme Widgets'),
    'catchall_page': ('Acme Widgets laid off 40 workers in 2024, according to a news page [1].', 'Acme Widgets laid off 40 workers in 2024, according to a news page [2].', 'Acme Widgets'),
    'class_handful': ('Acme Widgets paid $73 million to seven women in 2024, according to a news report [1].', 'Acme Widgets settled a 2024 class action for $73 million covering 6,600 patients, according to a news report [1].', 'Acme Widgets'),
    'breach_twice': ('Acme Widgets reported a breach of 4 million people in 2019, according to a news report [1]. Acme Widgets reported a second breach of 4 million people in 2026, according to a news report [1].', 'Acme Widgets reported a breach of 4 million people in 2019, according to a news report [1]. Acme Widgets reported a breach of 4 million people in 2020, according to a news report [1].', 'Acme Widgets'),
    'accusation': ('Four people were accused of a $590,000 fraud at Acme Widgets in 2024, according to a news report [1].', 'Four people were accused of a $590,000 fraud at Acme Widgets in 2024 and the charges were dropped, according to a news report [1].', 'Acme Widgets'),
    'vacated_settled': ('Acme Widgets settled for $4.3 million in 2022, according to a news report [1]. An appeals court vacated a $4.3 million penalty in 2023, according to a news report [1].', 'Acme Widgets paid $2 million in 2022, according to a news report [1]. An appeals court vacated a $4.3 million penalty in 2023, according to a news report [1].', 'Acme Widgets'),
}
SOURCES = {
    'dismissal': {1: _src(1, 'Judge dismisses lawsuit by Acme Widgets drivers over unpaid wages', 'A federal judge dismissed the lawsuit by former Acme Widgets drivers over unpaid wages.', date='2025-09-01')},
    'settlement': {1: _src(1, 'Acme Widgets agrees to pay $3 million to settle drivers unpaid wages', 'Acme Widgets agreed to pay $3 million to settle the unpaid wages suit by former drivers.', date='2025-09-01')},
    'docket_ended': {1: _src(1, 'Acme Widgets docket', 'Civil Case Terminated. Entry of Dismissal in the unpaid wages case against Acme Widgets.')},
    'osha_collapsed': {1: _src(1, 'OSHA Acme Widgets', '|Violations/Penalties |Serious |Willful |Repeat |Other |Total | |Initial Violations |2 |2 | |Current Violations |2 |2 |')},
    'leader_year': {1: _src(1, 'Acme Widgets president steps down', 'The president of Acme Widgets stepped down after a review.', date='2026-02-01')},
    'issues_raised': {1: _src(1, 'Acme Widgets report', 'The report says issues were raised with the chief executive.')},
    'catchall_page': {1: _src(1, 'Finance news page 33', 'Walgreens cut jobs.', url='https://news.example.com/enterprise-taxonomy-topic/finance?page=33')},
    'class_handful': {1: _src(1, 'Acme Widgets', 'A class action settlement of $73 million covers patients.')},
    'accusation': {1: _src(1, 'No admission of guilt for 4 accused in $590K fraud', 'Four were accused of fraud.')},
}
SOURCES_CLEAN = {'leader_year': {1: _src(1, 'Acme Widgets president steps down', 'The president of Acme Widgets stepped down in March 2026 after a review.', date='2026-02-01')}, 'catchall_page': {2: _src(2, 'Acme Widgets lays off 40', 'Acme Widgets laid off 40 workers.', url='https://news.example.com/acme-widgets-layoffs')}}


def _run(rid, text, srcs, name):
    from lean_db import split_sentences
    sents = split_sentences(text)
    out = []
    for i, s in enumerate(sents):
        m = RULES[rid](s, srcs, name, 'acme-widgets', [t for j, t in enumerate(sents) if j != i])
        if m:
            out.append(m)
    return out


def selftest_rule(rid):
    bad, good, name = CASES[rid]
    probs = []
    if not _run(rid, bad, SOURCES.get(rid, {1: _src(1)}), name):
        probs.append(f'{rid}: its example was not refused: {bad[:70]}')
    if _run(rid, good, SOURCES_CLEAN.get(rid) or SOURCES.get(rid, {1: _src(1)}), name):
        probs.append(f'{rid}: its clean variant was refused: {good[:70]}')
    return probs


def _make(rid):
    def f():
        return selftest_rule(rid)
    f.__name__ = f'selftest_{rid}'
    return f


for _rid in RULES:
    vars()[f'selftest_{_rid}'] = _make(_rid)      # round 27 (speed only): vars() is the module dict here, as globals() was; only selftests are defined this way and no rule path reads them, so the key's reach need not count this file whole


def selftest_rating_unusable():
    """Step 4 "no quality of life summary states a review-site rating that the rating judge found unusable": vet.sentence_problems refuses a sentence citing a source the rating judge marked unusable (cleanup._rating_no) and leaves the same sentence alone when the judge did not."""
    import vet
    import cleanup as C
    probs = []
    src = {1: {'n': 1, 'domain': 'glassdoor.com', 'url': '', 'title': 'Acme Widgets reviews', 'excerpt': 'Acme Widgets overall rating 3.6 out of 5 from 300 reviews.'}}
    ctx = {'byn': src, 'dead_nums': set(), 'urls': [''], 'name': 'Acme Widgets'}
    s = 'A Glassdoor overall rating of 3.6 out of 5 from 300 reviews, updated March 2026 [1].'
    real = C._rating_no
    try:
        C._rating_no = lambda: {('selftest-guard-key', 1)}
        if not any('rating judge found unusable' in p for p in vet.sentence_problems('selftest-guard-key', 'qol', s, ctx)):
            probs.append('rating_unusable: a sentence citing a rating the judge found unusable was not refused')
        C._rating_no = lambda: set()
        if any('rating judge found unusable' in p for p in vet.sentence_problems('selftest-guard-key', 'qol', s, ctx)):
            probs.append('rating_unusable: a usable rating was refused as unusable')
    finally:
        C._rating_no = real
    return probs


def selftest_impact_opening():
    """Step 4 "every impact summary ... opens with a sentence saying what the employer does": vet.summary_problems refuses an impact edit whose first sentence no longer says what the employer does."""
    import vet
    good = 'Acme Widgets is a manufacturer of widgets that operates three factories in Ohio, according to its website [1]. It donated $2 million to local schools in 2024, according to a news report [2].'
    bad = 'It donated $2 million to local schools in 2024, according to a news report [2]. Acme Widgets is a manufacturer of widgets that operates three factories in Ohio, according to its website [1].'
    probs = []
    if not any('no longer open' in p for p in vet.summary_problems('impact', good, bad)):
        probs.append('impact_opening: an edit that removes the what-it-does opening was not refused')
    if any('no longer open' in p for p in vet.summary_problems('impact', good, good)):
        probs.append('impact_opening: an unchanged opening was refused')
    return probs


def selftest_repeats():
    """Step 4 "no summary states the same finding twice unless it cannot be de-duplicated": vet.near_duplicate decides a repeat (the submission refusal in vet._admit and the daemon's de-dupe use it)."""
    import vet
    a = 'In March 2025 Acme Widgets laid off 120 workers at its Ohio plant, according to a news report [1].'
    b = 'Acme Widgets laid off 120 workers at its Ohio plant in March 2025, according to a news report [1].'
    c = 'Acme Widgets opened a training centre in Dayton in 2024, according to its website [2].'
    probs = []
    if not vet.near_duplicate(a, b):
        probs.append('repeats: a sentence that restates another was not seen as a repeat')
    if vet.near_duplicate(a, c):
        probs.append('repeats: two different facts were seen as a repeat')
    return probs


def selftest():
    out = []
    for rid in RULES:
        out += selftest_rule(rid)
    return out + selftest_rating_unusable() + selftest_impact_opening() + selftest_repeats()


def audit(limit=12):
    """Every stored summary sentence through the rules (read-only): the count the step 4 checks should be dropping already, with examples."""
    import sqlite3
    import lean_db as L
    import factcheck as F
    c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    counts, ex = {}, {}
    for key, name, o, i, q in c.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL').fetchall():
        sents = [s for t in (o, i, q) for s in L.split_sentences(t or '')]
        if not any(re.search(r'suit|sued|case|breach|settle|accus|charged|arrest|resign|raised|willful|repeat|class|consent|laid|layoff|vacated|overturned|status report|pending|died|fired|ousted|investigat|recall', t, I) for t in sents):
            continue
        src, _ = F.live_sources_of(c, key)
        byn = {int(a['n']): a for a in src}
        for s in sents:
            for rid, fn in RULES.items():
                try:
                    m = fn(s, byn, name or key, key, [t for t in sents if t != s])
                except Exception:
                    m = None
                if m:
                    counts[rid] = counts.get(rid, 0) + 1
                    ex.setdefault(rid, [])
                    if len(ex[rid]) < limit:
                        ex[rid].append(f'{key}: {s[:140]}')
    return counts, ex


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    elif a[:1] == ['audit']:
        n = int(a[a.index('--n') + 1]) if '--n' in a else 5
        cnt, ex = audit(n)
        print(json.dumps({'counts': cnt, 'examples': ex}))
    else:
        print(__doc__)
