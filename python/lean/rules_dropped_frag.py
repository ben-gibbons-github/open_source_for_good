"""Step 4 CANDIDATE rules (2026-12-04): GARBLED / FRAGMENT / WRONG-ENTITY-WORDING sentences left after sentence merges (hand-review family). Each is a pure function of one sentence and the employer's name;
style_rules.findings calls findings() through the plug tag 'frag'. They are CANDIDATES (rule_status): they count and report but never pull or refuse until golden.py rule-accept.
  frag_uncited_attrib  a sentence with no [n] that still carries a source attribution tail ("..., according to Wikipedia." / "the news report on reddit.com covers"): a cited sentence lost its marker in a merge.
                       (vet.uncited_sentences refuses uncited sentences at SUBMISSION and step 3 pulls them once; this rule is the stored-text audit finding for the merge case, so the sentence is named by shape.)
  frag_noverb          a cited sentence of 6+ words with no verb of any kind (a leftover noun phrase: "20,000 or more undergraduates on its campuses, according to X [3]"). Broader than sw_fragment (figure / lowercase / verb-first openings only).
  frag_public_company  a public body (school district, ISD, county, city, hospital, university, housing authority) called "the company" / "the firm" / "the business".
`selftest` / `scan [N]`: python/lean/dbc.sh py lean/rules_dropped_frag.py scan"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('frag_noverb', 'frag_public_company')      # frag_uncited_attrib was tried and dropped: 0 live hits (step 3 pull-uncited already clears them; vet.uncited_sentences refuses them at the door)

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
NO_EVID = re.compile(r'^Not enough evidence was available', re.I)
ATTRIB_TAIL = re.compile(r',?\s+according to\s+[^.\[]{2,80}\.?$', re.I)
PUBLIC_NAME = re.compile(r"\b(?:school district|independent school district|isd|unified school district|public schools?|county|city of|department of|housing authority|university|college|library|township|borough|municipality|ministry|council)\b", re.I)
COMPANY_WORD = re.compile(r"\b(?:The|the)\s+(?:company)(?:'s|’s)?(?!\s+(?:size|profile|page|name|rating|reviews?|listing|register|directory|database)\b)\b")
AUX = re.compile(r"\b(?:is|are|was|were|be|been|being|am|has|have|had|having|do|does|did|will|would|can|could|may|might|shall|should|must|said|says|say|got|gets|get|ran|run|held|hold|made|make|took|take|gave|give|saw|see|came|come|went|go|left|leave|won|win|lost|lose|paid|pay|sold|sell|built|build|began|begin|grew|grow|rose|rise|fell|fall|found|find|put|set|cut|read|spent|spend|stood|stand|sat|sit|kept|keep|met|meet|led|lead|bought|buy|brought|bring|chose|choose|wrote|write|knew|know|thought|think|told|tell|felt|feel|became|become|shows?|lists?|gives?|reports?|states?|notes?|covers?|offers?|includes?|employs?|serves?|operates?|provides?|reaches|ranks?|scores?|earns?|raises?|receives?|represents?|accounts?|describes?|holds?|lives?|works?|runs?|owns?|supports?|adds?)\b", re.I)
VERBISH = re.compile(r"\b[a-z]{2,}(?:ed|ing)\b", re.I)
VERB_S = re.compile(r"\b(?!(?:its|this|his|us|has|was|is|as|plus|less|status|business|according|across|various|always|sometimes|perhaps|news|series|focus|class|access|campus|process|analysis|bonus|gross|success|address|express|press|miss|bias|chaos|canvas|census|virus|services|programs|students|patients|employees|staff|customers|members|clients|users|cases|schools|children|families|people|workers|nurses|doctors|agencies|offices|countries|states|regions|branches|projects|products|units|seats|tasks|undergraduates|graduates|campuses|facilities|employers|resources|communities|districts|counties|cities)\b)[a-z]{3,}s\b")


def bare(s):
    return re.sub(r'\s+', ' ', CITE.sub('', s)).strip()


def uncited_attrib(s):
    if CITE.search(s) or NO_EVID.match(s.strip()):
        return False
    b = bare(s)
    return len(b.split()) >= 6 and bool(ATTRIB_TAIL.search(b) or re.search(r'\bthe (?:news )?(?:report|article|page|story) on [a-z0-9.-]+\.[a-z]{2,}\b', b, re.I))


NOVERB_OPEN = re.compile(r"^(?:(?:More|Less|Fewer) than|Over|Nearly|Almost|About|Around|Approximately|Roughly|Up to|At least|A|An|Some|Several|Many|Dozens of|Hundreds of|Thousands of|\d|[$€£]\s?\d)\b", re.I)
BASE_VERB = re.compile(r"\b(?:rely|depend|trust|believe|choose|wait|belong|contribute|participate|benefit|suffer|lack|shot|upheld|withheld|sent|stole|hit|fled|sank|drew|threw|fought|survive|appreciate|praise|love|like|enjoy|value|highlight|mention|complain|rate|rank|feel|consider|experience|report|cite|rule|dismiss|overturn|vacate|affirm|order|award|grant|deny|settle|agree|sign|approve|issue|file|fil|seek|demand|propose|vote|face|look|attend|shop|struck|strike|died|die|study|advertise|connect|care|enroll|teach|graduate|visit|pay|earn|struggle|unionize|win|sign|apply|ask|speak|stay|live|come|go|leave|join|reduce|increase|decline|drop|jump|surge|climb|slip|expand|shrink|merge|acquire|launch|announce|appoint|resign|retire|elect|vote|approve|reject|pass|fail|succeed|call|pledge|promise|plan|intend|aim|seek|try|tend|prefer|require|allow|ban|block|stop|halt|pause|resume|continue|finish|complete|deliver|ship|export|import|produce|generate|sell|deal|trade|invest|lend|borrow|owe|save|spend|waste|lack|miss|need|do|did|done|reach|serve|offer|provide|include|cover|support|employ|operate|run|hold|have|give|show|list|place|say|report|describe|state|record|rank|score|earn|receive|represent|account|work|live|own|add|make|take|bring|become|remain|stay|come|go|see|use|need|want|help|let|keep|move|grow|rise|fall|exist|belong|contain|comprise|total|number|range|span|stretch|lie|sit|stand|face|follow|lead|call|name|mean|count|form|open|close|start|begin|end|win|lose|pay|cost|spend|raise|fund|train|teach|treat|house|host|sell|buy|build|ask|tell|find|get|hire|post|rate|review|mention|note|claim|allege|accuse|charge|fine|sue|settle|plead|admit|deny|put|set|cut|saw|made|took|held|gave|broke|heard|grew|rose|fell|began|won|lost|paid|sold|built|found|got|ran|came|went|left|met|led|spent|kept|told|knew|wrote|chose)\b", re.I)
PRE_NOUN = re.compile(r"(?:\b(?:the|a|an|of|and|or|in|on|at|for|with|from|to|by|its|their|his|her|our|that|this|these|those|than|over|under|per|about|around|nearly|almost|including|across|between|among|more|less|fewer|many|several|some|all|both|each|every|other|two|three|four|five|six|seven|eight|nine|ten|\d[\d,.%]*[a-z]?)\s+(?:[A-Za-z0-9'’.-]+\s+){0,3}?)\Z", re.I)


def noverb(s):
    """An opening that is a quantity / indefinite noun phrase and holds no verb at all (no auxiliary, base or irregular verb, -ed / -ing word, or -s word that is not a plain plural after a determiner / preposition / number)."""
    b = bare(s)
    b = ATTRIB_TAIL.sub('', b)
    w = b.split()
    if len(w) < 6 or not CITE.search(s) or NO_EVID.match(b) or not NOVERB_OPEN.match(b):
        return False
    if AUX.search(b) or BASE_VERB.search(b) or VERBISH.search(b):
        return False
    for m in VERB_S.finditer(b):
        if True:
            return False      # an -s word that is not a plain plural noun: take it for a verb
    return True


METRIC_OPEN = re.compile(r"^(?:(?:Net|Total|Full-year|Annual|Operating|Overall)\s+)*(?:revenues?|expenses|liabilities|debts?|assets|income|EBITDA|profit|loss|funding|ratings?|career opportunities|compensation and benefits|work-life balance|an? (?:overall )?rating)\b", re.I)
METRIC_NOUNS = re.compile(r"\b(?:revenues?|expenses|liabilities|debts?|assets|income|EBITDA|profit|losses|loss|funding|ratings?|reviews?|total|overall|net|full-year|annual|operating|career opportunities|compensation and benefits|work-life balance|million|billion|thousand|euros?|dollars?|stars?|tax year|filing|salaries|growth|percent)\b", re.I)
METRIC_TAIL = re.compile(r",?\s+(?:updated|as listed by|as reported by|as shown by)\s+[^,.\[]{2,60}", re.I)


def noverb_metric(s):
    """2026-12-04 CANDIDATE (golden batches 3 and 4: about 12 hand-read failures): a cited sentence that opens on a financial or rating noun ("Revenue of $4.68 million and assets of $1.38 million, according to its 2023 filing [38].",
    "An overall rating of 3.5 from 13 reviews, updated July 2025 [75].") and holds no verb: the source name and the update marker are taken off first."""
    b = ATTRIB_TAIL.sub('', bare(s))
    b = METRIC_TAIL.sub('', b)
    w = b.split()
    if len(w) < 5 or not CITE.search(s) or NO_EVID.match(b) or not METRIC_OPEN.match(b):
        return False
    b = METRIC_NOUNS.sub(' ', b)      # the metric vocabulary is nouns here (total, assets, ratings, reviews), never the verb the checks below look for
    if AUX.search(b) or BASE_VERB.search(b) or VERBISH.search(b):
        return False
    return not any(True for _ in VERB_S.finditer(b))


def public_company(s, name):
    if not name or not PUBLIC_NAME.search(name) or re.search(r"\b(?:llc|inc|corp|gmbh|ltd|limited|plc|ag|co|services|brands|holdings|group|healthcare|home care|physicians|contact|charities|board|health|senior living|otolaryngologists)\b", name, re.I):
        return False
    b = bare(s)
    m = COMPANY_WORD.search(b)
    if not m:
        return False
    # "the company" naming a vendor / parent / other entity: only the sentence's own subject (opening words) is flagged
    return m.start() <= 3


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    for f, ss in sents.items():
        for s in ss:
            try:
                if noverb(s):
                    add('frag_noverb', (f, s))
                if noverb_metric(s):
                    pass      # frag_metric was REJECTED 2026-12-04 (golden set: it flags the financial-statement style writers use); the function stays for a retry, nothing is added
                if public_company(s, name):
                    add('frag_public_company', (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    if not uncited_attrib('The university enrolls most of its students from the state, according to Wikipedia.'):
        bad.append('uncited')
    if uncited_attrib('The university enrolls most of its students from the state, according to Wikipedia [3].'):
        bad.append('uncited ok')
    if not noverb('More than 100 cases in four facilities in Ohio [3].'):
        bad.append('noverb')
    if noverb('The district employs 3,000 staff [3].'):
        bad.append('noverb ok')
    for ok in ('Debt of $728,219 in total liabilities, according to its 2023 IRS 990 filing [28].', 'Revenue of $4.68 million and assets of $1.38 million, according to its 2023 filing [38].',
               'An overall rating of 3.5 from 13 reviews, updated July 2025, according to its most-reviewed Indeed page [75].', 'Expenses of $12,521,136 against revenue of $12,230,978, according to the IRS 990 filing for tax year 2023 [51].'):
        if not noverb_metric(ok):
            bad.append('metric ' + ok[:20])
    for fine in ('Revenue was $4.68 million, according to its 2023 filing [38].', 'Revenue of $4.68 million rose from 2022, according to its filing [38].', 'The district employs 3,000 staff [3].'):
        if noverb_metric(fine):
            bad.append('metric ok ' + fine[:20])
    if not public_company('The company runs 40 schools [2].', 'Killeen ISD'):
        bad.append('pubco')
    if public_company('The company runs 40 schools [2].', 'Acme Inc'):
        bad.append('pubco ok')
    return bad


def scan(n=25):
    import sqlite3
    import random
    import lean_db as L
    con = sqlite3.connect('file:' + str(HERE / 'lean.sqlite') + '?mode=ro', uri=True)
    rows = con.execute("select key,name,impact_summary,org_summary,qol_summary from answers where status='published'").fetchall()
    hits = {r: [] for r in RULES}
    for key, name, a, b, c in rows:
        sents = {'impact': L.split_sentences(a), 'org': L.split_sentences(b), 'qol': L.split_sentences(c)}
        def add(rule, fs, _k=key):
            hits[rule].append((_k, fs[1]))
        findings(sents, {}, add, name=name)
    random.seed(7)
    for r in RULES:
        h = hits[r]
        print('==', r, len(h), 'sentences', len({k for k, _ in h}), 'employers of', len(rows))
        for k, s in random.sample(h, min(n, len(h))):
            print('  ', k, '|', s[:260])


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_dropped_frag selftest:', 'ok' if not b else b)
    elif len(sys.argv) > 1 and sys.argv[1] == 'scan':
        scan(int(sys.argv[2]) if len(sys.argv) > 2 else 25)
