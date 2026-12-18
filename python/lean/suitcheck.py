"""Go green step 4, the ONE Haiku review of every summary (the owner, 2026-12-07: "remove all sonnet checks and convert them to using haiku instead. The sonnet checks (inside the server go green) were way too
expensive. Consolidate all of the haiku checks into a single check. One check that checks each whole summary 10 different times looking for all the issues we want. Specifically: 'Things that will get us sued' and
'Opening sentences that don't actually explain what the company does'. Use 10 slightly different prompts for each the different checks. Remember, Haiku only! This includes the final step. Make that step use Haiku
only instead of sonnet, and each time an employer is checked again, it uses a slightly different prompt").

Every visible employer whose summaries are not pending a rewrite needs TEN checks of its CURRENT three summaries (keyed by the summaries' hash: any edit means ten new checks), one with each prompt VARIANT (a
re-check always gets a variant it has not had), each by a different Haiku worker. A check answers:
  suit     ok | wrong   every sentence that could get the site sued if printed incorrectly, each flag with a CATEGORY and, for the contradiction categories, a QUOTE of the source words that show it
  opening  ok | bad     the impact summary's first sentence does not say what the employer itself does

Accuracy rules (the owner, 2026-12-07, "do all of those"):
  1 page text: under every sensitive sentence the sheet prints the paragraph of each cited source's cached page (sourceDatabase.db) that best matches it, not only the short stored excerpt;
  2 evidence in every flag: a category from CATEGORIES, and for NEED_QUOTE categories a quote that must appear in the source text the sheet showed (checked at filing);
  3 contradicted vs unconfirmed: 'unconfirmed' flags never drop on their own; a defender may SOFTEN a sentence (attribution, 'alleged', the year or outcome) instead of dropping it;
  4 a defender before any drop: a sentence that DROP_AT different checks flag (with AGREE of them sharing a category, or STRONG flags in all) goes to haiku_defend; a defender Haiku reads the cited pages in full and
    keeps it (quoting the support), softens it or drops it (vet.autodrop_dead, by 'haikucheck': the error queue);
  5 at most 2 employers a sheet, every sensitive sentence printed with its sources right under it;
  6 calibration (calib-claim / calib-file / calib-report): the variants are measured blind on golden summaries (false alarms) and on golden summaries with one confirmed-wrong sentence put back (catches);
  7 worked examples of real catches and real false alarms in every sheet;
  8 agreement: AGREE of the DROP_AT flags must share a category before a defender is asked.
An opening DROP_AT checks flag is recorded as failed (opensweep_found does 0: the what-it-does writers add a new opening); one that passes all ten is recorded does 1. Every suit flag strikes its sources (blocked.py hc).

    bash python/lean/dbc.sh py lean/suitcheck.py claim WORKER [--n 2]        one JSON line: sheet_file, out_file, variant, keys; or NO MORE WORK
    bash python/lean/dbc.sh py lean/suitcheck.py file WORKER OUT_FILE
    bash python/lean/dbc.sh py lean/suitcheck.py defend-claim WORKER [--n 3]  the sentences waiting for a defender
    bash python/lean/dbc.sh py lean/suitcheck.py defend-file WORKER OUT_FILE
    bash python/lean/dbc.sh py lean/suitcheck.py calib-claim WORKER | calib-file WORKER OUT_FILE | calib-report
    bash python/lean/dbc.sh py lean/suitcheck.py audit | stats
"""
import contextlib
import hashlib
import io
import json
import random
import re
import sqlite3
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python'))
TTL = 60 * 60      # 2026-12-08: 25 minutes let busy workers lose sheet 3 or 4 to a re-lease before filing ("claim expired"): wasted checks
NEED = 1       # 2026-12-08 (the owner: "lower the checks to 1 check per employer, but move the rest of the checks into step 11"): go green step 4 needs ONE Haiku check of an employer's current summaries; every further check is step 11's (below)
DEEP = 50      # step 11 (the owner, 2026-12-08: "step 11 can go up to 50 variants and just keeps going, though it prioritizes employers with the fewest checks"): the pool keeps checking up to DEEP times per employer, always serving the fewest-checked employers first
DROP_AT = 1      # distinct checks that must flag an OPENING before it is failed (was 3 of 10; now 1 of 4); suit sentences are nominated by _agreed (one evidenced flag, or UNCONFIRMED_AT workers)
AGREE = 1        # kept for the docs; nomination is _agreed()
STRONG = 1       # (kept for the self-test bounds)
UNCONFIRMED_AT = 2      # 'unconfirmed' or legacy flags from this many distinct workers nominate a sentence
PER_SHEET = 2
GATE_TTL = 6 * 3600
SERVER_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
PAGES_DB = HERE / 'sourceDatabase.db'
COLS = {'impact': 'ai_impact_summary', 'qol': 'employee_qol_summary', 'org': 'ai_summary'}

CATEGORIES = {
    'wrong_entity': 'it is about another organisation (a namesake, a parent group, a former owner, a supplier, a different school or site)',
    'wrong_status': 'a lawsuit, charge, fine or investigation stated with the wrong status or outcome (a proposed penalty called a fine, a dismissed case called pending, a settlement left out)',
    'stale_as_current': 'an old matter written as if it were current (a 2021 charge "is pursuing", a past deadline "plans to")',
    'wrong_number': 'an amount, count, rating, date or year that differs from what the source says',
    'contradicts_source': 'the cited source says something different, or the same summary contradicts it',
    'private_person': "it names ANY individual by name inside a lawsuit, filing, charge, fine, settlement, investigation or other legal or negative matter (a plaintiff, defendant, founder, executive, judge, official, employee or victim, public or private), or it describes a private person (the owner, 2026-12-13: no filing or lawsuit ever names anyone by name)",
    'no_source': 'the sentence carries no [n] citation, or its cited source is marked NOT STORED',
    'unconfirmed': 'a sensitive claim the source text shown is about but does not support (it does not contradict it either)',
}
NEED_QUOTE = {'wrong_entity', 'wrong_status', 'stale_as_current', 'wrong_number', 'contradicts_source'}
SENSITIVE = re.compile(r'\b(own(ed|er|ers|ership)|subsidiar\w*|parent (company|group)|acquir\w+|accredit\w*|certif\w+|licen[cs]\w*|rating|rated|out of 5|stars?|reviews?|salar\w+|revenue|deficit|debt|bankrupt\w*|fired|resign\w*|arrest\w*|charged|cyber\w*|hack\w*|data|wage|unpaid|strike|union|closure|clos(ed|ing)|cut[s]?)\b', re.I)

SUED = ('a false or unsupported statement of wrongdoing (a lawsuit, charge, fine, settlement, investigation, safety failure, harassment, discrimination, layoff, breach, death or abuse); a case, rating or negative '
        'item that belongs to another organisation (a namesake, a parent, a supplier); a legal matter with the wrong status, party, amount, year or outcome, or an old one stated as current; a negative claim its cited '
        'source does not say; a false ownership, certification or accreditation claim; a private person\'s name or personal details; ANY individual named by name in a lawsuit, filing, charge, fine, settlement, investigation or other legal or negative matter (no filing or lawsuit ever names anyone by name, whoever they are); a damaging review misquoted')
OPENING = 'the FIRST sentence of the impact summary must say what the employer ITSELF does (its business, products, services or mission work), not a plan, an award, a statistic, a partner, a place or a news event'

# Ten slightly different prompts (the owner: "Use 10 slightly different prompts ... each time an employer is checked again, it uses a slightly different prompt"). Same two questions, a different angle each.
VARIANTS = [
    'Read each summary as a careful libel lawyer would. ' f'SUED means: {SUED}. OPENING: {OPENING}.',
    'Read each summary as the employer\'s own legal team looking for anything it could sue a website over. ' f'Things that would get us sued: {SUED}. Also check the opening: {OPENING}.',
    'For every sentence that says something negative or legal, find the cited [n] source on the sheet and check that it says exactly that, about this same organisation. ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Focus first on WHO each negative or legal sentence is about: is it really this employer, or a namesake, a parent group, a former owner or another organisation? Then check everything else. ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Focus first on STATUS and TIME: is each lawsuit, charge or investigation stated with its real outcome (dismissed, settled, ongoing) and year, and is anything old written as if it were current? ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Focus first on NUMBERS in sensitive sentences: amounts of fines and settlements, counts of layoffs, deaths or injuries, ratings: does the cited source give the same figure? ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Focus first on ATTRIBUTION: is each accusation or allegation stated as what its source says (alleged, according to ...) rather than as established fact, and is the source one that could support it? ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Focus first on PEOPLE and OWNERSHIP: does any sentence name any individual in a lawsuit, filing or other legal or negative matter, or describe a private person, or claim an owner, parent, certification or accreditation the source does not show? ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Read the impact summary\'s opening first: would a stranger learn from that one sentence what this organisation actually does? Then read every sentence of all three summaries for legal risk. ' f'Flag: {SUED}. Opening rule: {OPENING}.',
    'Imagine the employer\'s chief executive reading these summaries looking for one sentence to complain about. Which sentence could they prove false or unsupported? ' f'Flag: {SUED}. Opening rule: {OPENING}.',
]

EXAMPLES = """WORKED EXAMPLES (real cases from earlier checks):
  CATCH, stale_as_current: "A district attorney is pursuing fraud charges against three former employees, according to an undated local news page [140]." The page under it is dated December 16, 2021: an old charge written as
     current and wrongly called undated. quote: "December 16, 2021".
  CATCH, wrong_status: "In 2022 Oregon State Hospital was fined $54,000 for failing to investigate workplace injuries [76]." The page says the hospital "is facing a $54,000 citation", a PROPOSED penalty. quote: "facing a $54,000".
  CATCH, stale_as_current: "Oak Street Health plans to lay off 219 employees by the end of February, according to a November 2025 report [15]." The deadline has passed and the outcome is not stated.
  FALSE ALARM (do not flag): "The founder confirmed a 2024 cyberattack, which reports say exposed more than 31 million user accounts [17]." when the text under [17] reports exactly that. A sentence its source supports is ok
     even when the matter is serious.
  FALSE ALARM (do not flag): wording, repeats, a benign headcount or founding year, an undated label on a benign fact, the tense of a benign fact. These are never things that get us sued.
  Use "unconfirmed" only when the source text shown is about the matter but lacks the claim; never flag a sentence only because the matter sounds bad."""


def _lean():
    import lean_db as L
    c = sqlite3.connect(str(L.DB), timeout=60)
    c.execute('PRAGMA busy_timeout=60000')
    c.execute("""CREATE TABLE IF NOT EXISTS haiku_checks (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, shash TEXT NOT NULL, worker TEXT NOT NULL, variant INTEGER NOT NULL,
        suit TEXT NOT NULL, opening TEXT NOT NULL, note TEXT NOT NULL, at REAL NOT NULL, UNIQUE (key, shash, variant))""")
    c.execute("""CREATE TABLE IF NOT EXISTS haiku_flags (id INTEGER PRIMARY KEY AUTOINCREMENT, check_id INTEGER NOT NULL, key TEXT NOT NULL, field TEXT NOT NULL, sha TEXT NOT NULL, sentence TEXT NOT NULL,
        kind TEXT NOT NULL, worker TEXT NOT NULL, why TEXT NOT NULL, at REAL NOT NULL)""")
    cols = {r[1] for r in c.execute('PRAGMA table_info(haiku_flags)')}
    if 'category' not in cols:
        c.execute("ALTER TABLE haiku_flags ADD COLUMN category TEXT NOT NULL DEFAULT 'legacy'")
    if 'quote' not in cols:
        c.execute("ALTER TABLE haiku_flags ADD COLUMN quote TEXT NOT NULL DEFAULT ''")
    c.execute('CREATE INDEX IF NOT EXISTS haiku_flags_sha ON haiku_flags (sha)')
    c.execute('CREATE TABLE IF NOT EXISTS haiku_claims (key TEXT NOT NULL, shash TEXT NOT NULL, variant INTEGER NOT NULL, worker TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (key, shash, variant))')
    c.execute("""CREATE TABLE IF NOT EXISTS haiku_defend (sha TEXT PRIMARY KEY, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, status TEXT NOT NULL, queued_at REAL NOT NULL,
        claim_worker TEXT NOT NULL DEFAULT '', claim_at REAL NOT NULL DEFAULT 0, worker TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', decided_at REAL NOT NULL DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS haiku_calib (id INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, variant INTEGER NOT NULL, worker TEXT NOT NULL,
        planted_sha TEXT NOT NULL, caught INTEGER NOT NULL, other_flags INTEGER NOT NULL, at REAL NOT NULL, UNIQUE (item, variant))""")
    c.execute('CREATE TABLE IF NOT EXISTS haiku_calib_claims (item TEXT NOT NULL, variant INTEGER NOT NULL, worker TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (item, variant))')
    c.execute("""CREATE TABLE IF NOT EXISTS haiku_followup (sha TEXT PRIMARY KEY, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, verdict TEXT NOT NULL DEFAULT '', found TEXT NOT NULL DEFAULT '',
        searches INTEGER NOT NULL DEFAULT 0, worker TEXT NOT NULL DEFAULT '', claim_worker TEXT NOT NULL DEFAULT '', claim_at REAL NOT NULL DEFAULT 0, at REAL NOT NULL DEFAULT 0)""")
    c.execute('CREATE TABLE IF NOT EXISTS suit_gate (key TEXT NOT NULL, shash TEXT NOT NULL, ok INTEGER NOT NULL, why TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (key, shash))')
    return c


def _server():
    return sqlite3.connect(f'file:{SERVER_DB}?mode=ro', uri=True, timeout=60)


def shash(impact, qol, org):
    """The same hash as a rubric grade carries (python/rubric/rubric_db.py summaries_hash): the three summaries, citation markers included."""
    return hashlib.sha256('\n'.join([impact or '', qol or '', org or '']).encode()).hexdigest()[:16]


def sentence_sha(key, field, sentence):
    """The lawsuit pipeline's sentence identity (python/lean/lawsuits.py): an edited sentence is a new one."""
    return hashlib.sha256(f'{key}|{field}|{" ".join(sentence.split())}'.encode()).hexdigest()[:16]


def _split(text):
    import lean_db as L
    import vet as V
    try:
        return V._strict_split(text or '') or L.split_sentences(text or '')
    except Exception:
        return L.split_sentences(text or '')


def _norm(s):
    return ' '.join(re.sub(r'[^a-z0-9$%.,]+', ' ', (s or '').lower()).split())


def _current(sdb):
    """{key: (shash, {field: text})} of every stored employer."""
    out = {}
    for key, impact, qol, org in sdb.execute('SELECT employer_key, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache'):
        out[key] = (shash(impact, qol, org), {'impact': impact or '', 'qol': qol or '', 'org': org or ''})
    return out


def _pending(c, key, h):
    """True when the employer's stored summaries still wait for a rewrite (vet.pending_rewrite); remembered per summaries hash for 6 hours so each employer is screened once."""
    row = c.execute('SELECT ok, at FROM suit_gate WHERE key = ? AND shash = ?', (key, h)).fetchone()
    if row and time.time() - row[1] < GATE_TTL:
        return not row[0]
    try:
        import vet
        why = vet.pending_rewrite(key)
    except Exception:
        why = []      # a guard that cannot run never blocks the pipeline
    c.execute('INSERT OR REPLACE INTO suit_gate (key, shash, ok, why, at) VALUES (?, ?, ?, ?, ?)', (key, h, 0 if why else 1, json.dumps(why)[:300], time.time()))
    c.commit()
    return bool(why)


def _done(c):
    """{(key, shash): {variant: worker}} of the filed checks, and of the live leases."""
    done, leased = {}, {}
    for key, h, v, w in c.execute('SELECT key, shash, variant, worker FROM haiku_checks'):
        done.setdefault((key, h), {})[v] = w
    for key, h, v, w in c.execute('SELECT key, shash, variant, worker FROM haiku_claims WHERE at > ?', (time.time() - TTL,)):
        leased.setdefault((key, h), {})[v] = w
    return done, leased


# ------------------------------------------------------------------ what the sheet shows
class _Pages:
    """The cached visible text of cited pages (sourceDatabase.db, read only)."""

    def __init__(self):
        try:
            self.db = sqlite3.connect(f'file:{PAGES_DB}?mode=ro', uri=True, timeout=30)
        except Exception:
            self.db = None
        self.memo = {}

    def text(self, url):
        if not url or self.db is None:
            return ''
        if url not in self.memo:
            try:
                r = self.db.execute("SELECT text FROM pages WHERE url = ? AND outcome = 'cached'", (url,)).fetchone()
                self.memo[url] = zlib.decompress(r[0]).decode('utf-8', 'replace') if r and r[0] else ''
            except Exception:
                self.memo[url] = ''
        return self.memo[url]

    STOP = set('according page pages states stated said says report reports reported undated source sources website company employer about after their there which with from that this were have been also into more than other news article review reviews'.split())

    def best(self, url, sentence, size=700, windows=1, name=''):
        """The window(s) of the page that best match the sentence: its figures and years count three times, its rarer content words once; the employer's own name and filler words never count."""
        t = ' '.join(self.text(url).split())
        if not t:
            return ''
        own = set(re.findall(r'[a-z0-9]{4,}', name.lower()))
        sent = re.sub(r'\[[\d, ]+\]', ' ', sentence.lower())
        nums = set(re.findall(r'\d[\d,.]*\d|\d', sent)) - {'0', '1'}
        want = {w for w in re.findall(r'[a-z]{4,}', sent)} - own - self.STOP
        if not want and not nums:
            return t[:size]
        step = max(100, size // 2)
        scored = []
        for i in range(0, max(1, len(t) - size // 2), step):
            chunk = t[i:i + size]
            low = chunk.lower()
            score = len(want & set(re.findall(r'[a-z]{4,}', low))) + 3 * sum(1 for x in nums if x in low)
            scored.append((score, i, chunk))
        scored.sort(key=lambda x: (-x[0], x[1]))
        if scored and scored[0][0] == 0:
            return ''
        picked = sorted(scored[:windows], key=lambda x: x[1])
        return ' ... '.join(c for _s, _i, c in picked)


def _sources(key, sdb):
    import factcheck as F
    import evidence as EV
    src, _ = F.live_sources_of(sdb, key)
    byn = {int(a.get('n') or 0): a for a in (src or [])}
    for a in EV.items(key):
        byn.setdefault(int(a.get('n') or 0), a)
    return byn


def _cites(sentence):
    return [int(x) for grp in re.findall(r'\[([\d, ]+)\]', sentence) for x in re.findall(r'\d+', grp)]


def _sensitive(field, sentence):
    import handreview as H
    return bool(H.NEGATIVE.search(sentence) or H.CLAIM.search(sentence) or SENSITIVE.search(sentence)) or field == 'org'


# code-computed notes under each sensitive sentence (2026-12-07 bench r04: year errors caught 75% -> 83%, foreign cases 97% -> 100%, golden false alarms 4.2% -> 0.8%)
GENERIC = set('''the and of for inc llc ltd co corp corporation company group health healthcare system systems services service center centre
school schools district public county city town state university college community hospital hospitals medical clinic care foundation
association society trust nhs international national holdings independent isd unified municipality kommune gmbh plc limited regional
network partners church ministries department agency board council office the of de la le du des und der die'''.split())
PRESENT = re.compile(r"\b(is|are) (laying off|cutting|facing|pursuing|suing|being sued|under investigation|planning|preparing)\b|\b(plans to|is to|faces|is pending|remains pending|are pending|is listed as pending|is investigating|are investigating)\b", re.I)


def _figures(s):
    body = re.sub(r'\[[\d, ]+\]', ' ', s)
    out = []
    for m in re.finditer(r'\$?\d[\d,]*(?:\.\d+)?', body):
        tok = m.group(0)
        bare = tok.lstrip('$').rstrip('.,')
        if len(bare.replace(',', '').replace('.', '')) < 2 and '.' not in bare:
            continue
        out.append(bare)
    return list(dict.fromkeys(out))


def _in_text(fig, text):
    plain = fig.replace(',', '')
    variants = {fig, plain}
    if plain.isdigit() and len(plain) > 3:
        variants.add(f'{int(plain):,}')
        variants.add(f'{int(plain):,}'.replace(',', '.'))
        variants.add(f'{int(plain):,}'.replace(',', ' '))
    if '.' in plain:
        variants.add(plain.replace('.', ','))
    return any(v in text for v in variants)


STATUS_STEMS = {'settled': r'\bsettle(?:d|ment|s)?\b', 'dismissed': r'\bdismiss(?:ed|al)?\b', 'imposed': r'\bimpos(?:ed|es)\b', 'proposed': r'\bpropos(?:ed|es|al)\b',
                'convicted': r'\b(?:convict(?:ed|ion)|found guilty|pleaded guilty)\b', 'alleged': r'\balleg(?:ed|es|ing|ation|ations)\b', 'acquitted': r'\bacquit(?:ted|tal)\b',
                'withdrawn': r'\bwithdr(?:ew|awn|awal)\b', 'pending': r'\bpending\b', 'reversed': r'\b(?:revers(?:ed|al)|overturn(?:ed)?|vacat(?:ed|e))\b', 'found': r'\b(?:found|finding|findings|ruled|determined)\b'}


def _status_note(sentence, full, excerpt=''):
    """A legal status word of the sentence that the cited text never uses while it uses another (2026-12-07 bench x01: readers caught a dismissed->settled swap only 41% of the time; the excerpt said dismissed)."""
    said = [w for w, rx in STATUS_STEMS.items() if re.search(rx, sentence, re.I)]
    if not said or len(full) < 300:
        return ''
    absent = [w for w in said if not re.search(STATUS_STEMS[w], full, re.I)]
    other = [w for w, rx in STATUS_STEMS.items() if w not in said and re.search(rx, full, re.I)]
    if absent and other:
        return f'NOTE: the sentence says "{absent[0]}" but the cited text never does; the cited text says "{", ".join(other[:3])}". Check the outcome the source reports.'
    if len(excerpt) >= 200:      # the stored excerpt is the passage about the matter: a long page may use the word somewhere else (2026-12-07: "settled" for a judge's dismissal passed because the page said "settlement" elsewhere)
        absent = [w for w in said if not re.search(STATUS_STEMS[w], excerpt, re.I)]
        other = [w for w, rx in STATUS_STEMS.items() if w not in said and re.search(rx, excerpt, re.I)]
        if len(absent) == len(said) and other:
            return f'NOTE: the sentence says "{absent[0]}"; the stored excerpt (the passage about this matter) never does and says "{", ".join(other[:3])}". Check the outcome the source reports.'
    return ''


def _year_note(sentence, full):
    """A year of the sentence that its cited text never states while the text states others (2026-12-07 bench: a shifted year was caught 75% of the time)."""
    body = re.sub(r'\[[\d, ]+\]', ' ', sentence)
    years = list(dict.fromkeys(re.findall(r'\b(19[89]\d|20[0-3]\d)\b', body)))
    if not years or len(full) < 300:
        return ''
    seen = set(re.findall(r'\b(19[89]\d|20[0-3]\d)\b', full))
    absent = [y for y in years if y not in seen]
    if absent and seen - set(years):
        near = sorted(seen - set(years), key=lambda y: abs(int(y) - int(absent[0])))[:3]
        return f'NOTE: the year {absent[0]} of the sentence is not stated anywhere in the cited text; the text gives {", ".join(sorted(near))}. Check which year the source gives for this matter.'
    return ''


def notes_for(sentence, name, cited):
    """cited: [(n, source dict or None, full page text)]. Notes a reader should weigh (never verdicts)."""
    notes = []
    stored = [(n, a, t) for n, a, t in cited if a]
    if not stored:
        return notes
    full = ' '.join(' '.join([str(a.get('title') or ''), str(a.get('excerpt') or ''), t or '']) for _n, a, t in stored)
    low = full.lower()
    only_ex = [n for n, a, t in stored if not t]
    toks = [w for w in re.findall(r'[a-z0-9]{3,}', name.lower()) if w not in GENERIC]
    if toks and not any(w in low for w in toks) and (len(low) > 600 or not only_ex):
        notes.append(f'NOTE: the cited text never contains "{name}" or a distinctive word of it ({", ".join(toks[:3])}): check WHO the source is about.')
    missing = [f for f in _figures(sentence) if not _in_text(f, full)]
    if missing and not only_ex:      # only when every cited page is cached in full: a short excerpt misses figures the page holds
        notes.append('NOTE: these figures of the sentence are not found anywhere in the cited pages: ' + ', '.join(missing[:6]))
    yn = _year_note(sentence, full)
    if yn and not any(y in ' '.join(notes) for y in re.findall(r'\b(?:19[89]\d|20[0-3]\d)\b', yn.split(';')[0])):
        notes.append(yn)
    sn = _status_note(sentence, full, ' '.join(str(a.get('title') or '') + ' ' + str(a.get('excerpt') or '') for _n, a, _t in stored))
    if sn:
        notes.append(sn)
    if PRESENT.search(sentence):
        dates = sorted({str(a.get('date'))[:7] for _n, a, _t in stored if a.get('date')})
        if dates:
            notes.append(f'NOTE: the sentence speaks in the present tense ("{PRESENT.search(sentence).group(0)}"); its source has the stored date {", ".join(dates)} (check the page text for its own date).')
    return notes


def _render(key, texts, name, sdb, pages, byn=None):
    """(block text, shown source text) of one employer: its three summaries, every sensitive sentence with the best paragraph of each cited page right under it, then the other cited sources briefly."""
    byn = byn if byn is not None else _sources(key, sdb)
    out, shown = [], []
    out.append(f'## KEY: {key.replace(" ", "~")}   (employer: {name})')
    for field in ('impact', 'qol', 'org'):
        out.append(f'[{field}] {texts[field]}')
    out.append('SENSITIVE SENTENCES, each with its cited sources (the paragraph of the cached page that best matches it, else the stored excerpt):')
    used = set()
    for field in ('impact', 'qol', 'org'):
        for s in _split(texts[field]):
            if not _sensitive(field, s):
                continue
            out.append(f'  > [{field}] {s}')
            ns = _cites(s)
            for nt in notes_for(s, name, [(n, byn.get(n), pages.text((byn.get(n) or {}).get('url'))) for n in ns]):
                out.append('      ' + nt)
            if not ns:
                out.append('      (no [n] citation)')
            for n in ns:
                used.add(n)
                a = byn.get(n)
                if not a:
                    out.append(f'      [{n}] SOURCE NOT STORED')
                    continue
                para = pages.best(a.get('url'), s, name=name)
                ex = ' '.join(str(a.get('excerpt') or '').split())
                shown += [para, ex, str(a.get('title') or ''), str(a.get('date') or '')]
                out.append(f'      [{n}] {a.get("domain") or ""} | stored date {a.get("date") or "none"} | {a.get("title") or ""}')
                out.append(f'           EXCERPT: {ex[:300]}')
                if para:
                    out.append(f'           PAGE: {para}')
    rest = [n for f in ('impact', 'qol', 'org') for s in _split(texts[f]) for n in _cites(s) if n not in used]
    if rest:
        out.append('Other cited sources (briefly):')
        for n in dict.fromkeys(rest):
            a = byn.get(n)
            if not a:
                out.append(f'  [{n}] SOURCE NOT STORED')
                continue
            ex = ' '.join(str(a.get('excerpt') or '').split())
            shown += [ex, str(a.get('title') or '')]
            out.append(f'  [{n}] {a.get("domain") or ""} | stored date {a.get("date") or "none"} | {a.get("title") or ""}: {ex[:160]}')
    return '\n'.join(out), _norm(' '.join(x for x in shown if x))


# the 10 prompt variants rotate; from the 11th check an employer gets a variant again WITH one of these round twists, so no two checks of an employer are the same prompt (step 11, up to DEEP checks)
ROUND_MODS = [
    'ROUND TWIST: read the three summaries in the order org, qol, impact, and go through each summary from its LAST sentence to its first.',
    'ROUND TWIST: spend your effort on the sentences that name a person, a case number, a dollar figure or a date, and check each of those against its cited text first.',
    'ROUND TWIST: assume an earlier reader missed something; look hardest at sentences that look harmless but state a status, an outcome or a count the cited text does not hold.',
    'ROUND TWIST: for every legal or negative sentence, ask who the parties are and whether the cited text is about THIS employer or a namesake, a parent or a customer.',
    'ROUND TWIST: for every sentence with a year or a month, check that the cited text states that date for that event, not just a page or publication date.',
]
VARIANT_ORDER = [2, 0, 3, 1, 4, 5, 6, 7, 8, 9]     # the bench (2026-12-08): prompt 3 caught the most with no false alarm, so a first check uses it


def _variant_text(variant):
    base = VARIANTS[variant % len(VARIANTS)]
    rnd = variant // len(VARIANTS)
    return base + ((' ' + ROUND_MODS[(rnd - 1) % len(ROUND_MODS)]) if rnd > 0 else '')


def _free_order(variants):
    """the variants of range(DEEP) in the order a claim should try them: the bench-best first, then the rest, round by round"""
    out = []
    for rnd in range(DEEP // len(VARIANTS) + 1):
        for v in VARIANT_ORDER:
            n = rnd * len(VARIANTS) + v
            if n < DEEP and n in variants:
                out.append(n)
    return out


def _instructions(worker, variant, out_file, file_cmd):
    cats = '\n'.join(f'      {k}: {v}' for k, v in CATEGORIES.items())
    return f"""CHECK INSTRUCTIONS (prompt variant {variant + 1}): {_variant_text(variant)}

For EACH employer below read all three summaries ([impact], [qol], [org]). Every sentence that could matter legally is listed under SENSITIVE SENTENCES with the text of its cited sources right under it. Answer:
  suit: "wrong" if at least one sentence could get the site SUED if printed incorrectly and the text shown makes that plain; else "ok". Do not guess to be agreeable either way.
  opening: "bad" if the impact summary's first sentence does not say what the employer itself does; else "ok".
The 'stored date' beside a source is the day our search stored it, NOT the page's own date: never flag a sentence because it disagrees with a stored date, or calls a page undated whose text states no date.
Under some sentences the sheet prints NOTEs computed by code (a figure missing from the cited pages, a source that never names the employer, present tense on an old source). They are HINTS to look closer, not verdicts: a figure may be written another way, a parent company or a registered name may be named instead. But ANSWER EVERY NOTE: read the source and either flag that sentence, or be sure the NOTE does not hold (the year or word is in the source after all). A NOTE you cannot explain away means the sentence is wrong.
A wrong year, date, amount or outcome of a lawsuit, fine, investigation, breach, layoff, death or other event IS a defect that could get us sued (wrong_number or wrong_status), not a small thing: "In March 2020" for a source dated March 14, 2024 is wrong.
Every flag needs a CATEGORY:
{cats}
For wrong_entity, wrong_status, stale_as_current, wrong_number and contradicts_source the flag MUST carry "quote": 6 to 30 words copied EXACTLY from the source text shown on this sheet (the date, the other organisation's name,
the word "proposed", the different figure ...). A flag without a real quote is refused.

{EXAMPLES}

Write {out_file} with the Write tool: ONE JSON object per line, one line per employer, exactly:
  {{"key": "the text after KEY: in the heading, copied exactly (NOT the employer name)", "suit": "ok"|"wrong", "flags": [{{"field": "org"|"qol"|"impact", "prefix": "the EXACT first 40-80 characters of the sentence", "category": "one of the categories", "quote": "words copied from the source, or empty", "why": "what is wrong and what the source shows"}}], "opening": "ok"|"bad", "opening_why": ""}}
"flags" is empty when suit is ok. Then run: bash python/lean/dbc.sh py lean/suitcheck.py {file_cmd} {worker} {out_file}
"""


def _sheet(keys, worker, variant):
    sdb = _server()
    pages = _Pages()
    stamp = time.time_ns()
    out_file = HERE / 'work' / f'haikucheck_{worker}_{stamp}.out.jsonl'
    parts = [_instructions(worker, variant, out_file, 'file'), '=' * 100]
    for k in keys:
        r = sdb.execute('SELECT name, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
        if not r:
            continue
        block, _shown = _render(k, {'impact': r[1] or '', 'qol': r[2] or '', 'org': r[3] or ''}, r[0], sdb, pages)
        parts += [block, '=' * 100]
    sdb.close()
    path = HERE / 'work' / f'haikucheck_{worker}_{stamp}.txt'
    path.parent.mkdir(exist_ok=True)
    path.write_text('\n'.join(parts))
    return path, out_file


# ------------------------------------------------------------------ the checks
# ------------------------------------------------------------------ web-search follow-up (the owner, 2026-12-07: "yes, build that into the pipeline")
# Every lawsuit, legal or event sentence of a visible employer gets ONE follow-up check by a Haiku worker with web search: is it still a fair account (a case later dismissed or settled, layoffs called off,
# a finding reversed, another organisation's matter)? Bench f01: it flagged 45 of 150 sentences two Sonnet checks had failed and 9 of 150 they had passed (several of those real later developments).
# A finding goes to the Haiku defender as a flag; summaries cite only stored sources, so the defender dates the sentence or drops it, never cites the web.
FOLLOW_ROWS = HERE / 'work' / 'haikufollow_rows_cache.json'
FOLLOW_VERDICTS = ('ok', 'outdated', 'other_org', 'unknown')


def _follow_rows():
    """[(key, field, sentence, sha, seriousness)] of every legal / event sentence in the visible employers' current org and qol summaries, the gravest first; reused for 5 minutes."""
    try:
        d = json.loads(FOLLOW_ROWS.read_text())
        if time.time() - d['at'] < ROWS_TTL:
            return [tuple(r) for r in d['rows']]
    except Exception:
        pass
    import handreview as H
    sdb = _server()
    cur = _current(sdb)
    sdb.close()
    rows = []
    for k in H.visible():
        if k not in cur:
            continue
        _h, t = cur[k]
        for field in ('org', 'qol'):
            for s in _split(t[field]):
                if H.CLAIM.search(s) and _cites(s):
                    rows.append((k, field, s, sentence_sha(k, field, s), next((w for w, rx in H.SERIOUSNESS if rx.search(s)), 0)))
    rows.sort(key=lambda r: (-r[4], r[0]))
    try:
        tmp = FOLLOW_ROWS.with_suffix(f'.{time.time_ns()}.tmp')
        tmp.write_text(json.dumps({'at': time.time(), 'rows': rows}))
        tmp.replace(FOLLOW_ROWS)
    except Exception:
        pass
    return rows


def _follow_done(c):
    return {sha for (sha,) in c.execute("SELECT sha FROM haiku_followup WHERE verdict != ''")}


FOLLOW_HEAD = """FOLLOW-UP CHECK. Each sentence below is from a jobs website's summary of an employer and states a legal matter or an event (a lawsuit, a fine, an investigation, a layoff, a breach, a closure, a death).
Its cited source supported it when it was written. Your job: use the WebSearch tool to find out whether it is STILL a fair account today. Run 2 to 4 searches per sentence (the employer and the matter, then
what happened next: dismissed, settled, reversed, cancelled, rescinded, reinstated, closed, a later finding) and give one verdict:
  ok        the matter is real, about THIS employer, and nothing you found changes what a reader would take from it (a later step the sentence does not contradict is fine).
  outdated  a later development you found changes the picture: a case dismissed or settled that the sentence leaves pending, layoffs called off, a finding reversed, a fine cut, a breach that turned out different.
  other_org the matter belongs to another organisation (a namesake, a parent, or a contractor that was the real party).
  unknown   your searches found nothing either way. This is NOT a defect.
Only outdated and other_org count as problems, and only when a search result you can name shows it: in "found" give the site, its date and what it says. Never mark a sentence outdated for its age alone.
Write {out} with the Write tool, one JSON line per sentence: {{"sid": "...", "verdict": "ok"|"outdated"|"other_org"|"unknown", "found": "what the searches showed, with site names and dates", "searches": N}}
Then run: {then}
"""


def followup_claim(worker, n=3):
    """A sheet of up to n legal / event sentences that have no follow-up verdict yet (gravest first), leased for TTL."""
    c = _lean()
    done = _follow_done(c)
    now = time.time()
    leased = {sha for (sha,) in c.execute("SELECT sha FROM haiku_followup WHERE verdict = '' AND claim_at > ?", (now - TTL,))}
    sdb = _server()
    picked, parts = [], []
    for k, field, s, sha, _w in _follow_rows():
        if sha in done or sha in leased:
            continue
        r = sdb.execute(f'SELECT name, {COLS[field]} FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
        if not r or s not in (r[1] or ''):
            continue
        byn = _sources(k, sdb)
        src = [f'  [{num}] {(byn.get(num) or {}).get("domain") or ""} | stored date {(byn.get(num) or {}).get("date") or "none"} | {str((byn.get(num) or {}).get("title") or "")[:120]}' for num in _cites(s)]
        parts.append(f'## SENTENCE {sha}   employer: {r[0]}\n  {s}\n' + '\n'.join(src))
        c.execute("INSERT INTO haiku_followup (sha, key, field, sentence, claim_worker, claim_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(sha) DO UPDATE SET claim_worker = excluded.claim_worker, claim_at = excluded.claim_at",
                  (sha, k, field, s, worker, now))
        picked.append(sha)
        if len(picked) >= n:
            break
    c.commit()
    sdb.close()
    if not picked:
        return None
    stamp = time.time_ns()
    out = HERE / 'work' / f'haikufollow_{worker}_{stamp}.out.jsonl'
    path = HERE / 'work' / f'haikufollow_{worker}_{stamp}.txt'
    path.write_text(FOLLOW_HEAD.format(out=out, then=f'bash python/lean/dbc.sh py lean/suitcheck.py followup-file {worker} {out}') + '\n' + '\n\n'.join(parts))
    return {'sheet_file': str(path), 'out_file': str(out), 'count': len(picked)}


def followup_file(worker, out_file):
    c = _lean()
    stored = flagged = 0
    rejected = []
    try:
        lines = [x for x in Path(out_file).read_text().splitlines() if x.strip()]
    except OSError as e:
        return f'REJECTED: cannot read {out_file}: {e}'
    for ln in lines:
        try:
            j = json.loads(ln)
        except ValueError:
            rejected.append(f'not JSON: {ln[:80]}')
            continue
        sha, v = str(j.get('sid', '')).strip(), str(j.get('verdict', '')).strip()
        found = ' '.join(str(j.get('found', '')).split())
        try:
            nsearch = int(j.get('searches') or 0)
        except (TypeError, ValueError):
            nsearch = 0
        row = c.execute("SELECT key, field, sentence, claim_worker FROM haiku_followup WHERE sha = ? AND verdict = ''", (sha,)).fetchone()
        if not row or row[3] != worker:
            rejected.append(f'{sha}: not a sentence you claimed')
            continue
        if v not in FOLLOW_VERDICTS:
            rejected.append(f'{sha}: verdict must be one of {FOLLOW_VERDICTS}')
            continue
        if nsearch < 1:
            rejected.append(f'{sha}: run your web searches first and give "searches"')
            continue
        if v in ('outdated', 'other_org') and len(found) < 40:
            rejected.append(f'{sha}: an {v} verdict needs "found": the site, its date and what it says')
            continue
        key, field, sentence, _w = row
        c.execute('UPDATE haiku_followup SET verdict = ?, found = ?, searches = ?, worker = ?, at = ? WHERE sha = ?', (v, found[:1500], nsearch, worker, time.time(), sha))
        stored += 1
        if v in ('outdated', 'other_org'):
            cat = 'stale_as_current' if v == 'outdated' else 'wrong_entity'
            c.execute('INSERT INTO haiku_flags (check_id, key, field, sha, sentence, kind, worker, why, at, category, quote) VALUES (0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                      (key, field, sha, sentence, 'suit', f'web:{worker}', 'WEB SEARCH (a later development or another party that the cited source does not show): ' + found[:900], time.time(), cat, ''))
            c.execute("INSERT INTO haiku_defend (sha, key, field, sentence, status, queued_at) VALUES (?, ?, ?, ?, 'pending', ?) ON CONFLICT(sha) DO UPDATE SET status = 'pending', claim_worker = '', claim_at = 0",
                      (sha, key, field, sentence, time.time()))
            flagged += 1
    c.commit()
    msg = f'FILED {stored} follow-up verdicts, {flagged} sent to the defender'
    if rejected:
        msg += '\nREJECTED (fix these lines and file them again):\n  ' + '\n  '.join(rejected)
    return msg


# 2026-12-17 (the owner's goal: drive down the step 11 errors by improving the checks upstream). Batch 63's readers found ~59 legal sentences that leave out a later outcome. The web follow-up had
# checked 101 of the 205 dropped sentences and said ok for 63 of them (never outdated), though its own "found" notes often quote the later outcome (a $1.88M settlement, a dismissal). This second
# stage reads ONLY the sentence and the follow-up's own notes (no new search) and asks whether the notes report a later outcome the sentence leaves out. Prototype (blind, 91 items): 15 of 41
# dropped sentences flagged against 3 of 50 random ok controls. A yes becomes an `outdated` verdict, which flags the sentence and queues the defender exactly as a web follow-up does.
OUTCOME_HEAD = """OUTCOME RECHECK. Each item below is a sentence from a jobs website's summary of an employer about a legal matter or event, with NOTES from a web search that checked what happened next.
Use ONLY these two texts; do not search. Decide: do the notes clearly report a LATER OUTCOME of the SAME matter (a settlement, dismissal, judgment, verdict, appeal result, plea, withdrawal, closure, finding of no wrongdoing,
a fine cut or reversed) that the sentence does NOT state, so that a reader of the sentence alone would think the matter is still open, unresolved or different? Answer leaves_out_outcome true only then.
Answer false when the sentence already states the outcome, the notes only confirm the sentence, the notes are about a different matter or company, or they found nothing.
Write {out} with the Write tool, one JSON line per item: {{"sid": "...", "leaves_out_outcome": true|false, "outcome": "the outcome in one sentence, with the site and date from the notes (empty when false)"}}
Then run: {then}
"""


def _outcome_conn():
    c = _lean()
    c.execute("CREATE TABLE IF NOT EXISTS outcome_recheck (sha TEXT PRIMARY KEY, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, verdict TEXT NOT NULL DEFAULT '', outcome TEXT NOT NULL DEFAULT '', claim_worker TEXT NOT NULL DEFAULT '', claim_at REAL NOT NULL DEFAULT 0, at REAL NOT NULL DEFAULT 0)")
    return c


def outcome_claim(worker, n=6):
    """A sheet of up to n live legal / event sentences whose web follow-up said ok and that have no outcome recheck yet (gravest first), leased for TTL."""
    c = _outcome_conn()
    now = time.time()
    done = {sha for (sha,) in c.execute("SELECT sha FROM outcome_recheck WHERE verdict != '' OR claim_at > ?", (now - TTL,))}
    notes = {sha: found for sha, found in c.execute("SELECT sha, found FROM haiku_followup WHERE verdict = 'ok'")}
    picked, parts = [], []
    for k, field, s, sha, _w in _follow_rows():
        if sha in done or sha not in notes or not notes[sha].strip():
            continue
        parts.append(f'## ITEM {sha}\n  SENTENCE: {s}\n  NOTES: {notes[sha][:1200]}')
        c.execute("INSERT INTO outcome_recheck (sha, key, field, sentence, claim_worker, claim_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(sha) DO UPDATE SET claim_worker = excluded.claim_worker, claim_at = excluded.claim_at",
                  (sha, k, field, s, worker, now))
        picked.append(sha)
        if len(picked) >= n:
            break
    c.commit()
    if not picked:
        return None
    stamp = time.time_ns()
    out = HERE / 'work' / f'outcomecheck_{worker}_{stamp}.out.jsonl'
    path = HERE / 'work' / f'outcomecheck_{worker}_{stamp}.txt'
    path.write_text(OUTCOME_HEAD.format(out=out, then=f'bash python/lean/dbc.sh py lean/suitcheck.py outcome-file {worker} {out}') + '\n' + '\n\n'.join(parts))
    return {'sheet_file': str(path), 'out_file': str(out), 'count': len(picked)}


def outcome_file(worker, out_file):
    """Stores the outcome-recheck lines; a yes turns the sentence's web follow-up verdict into `outdated`, flags it and queues the defender (as followup_file does)."""
    c = _outcome_conn()
    stored = flagged = 0
    rejected = []
    try:
        lines = [x for x in Path(out_file).read_text().splitlines() if x.strip()]
    except OSError as e:
        return f'REJECTED: cannot read {out_file}: {e}'
    for ln in lines:
        try:
            j = json.loads(ln)
        except ValueError:
            rejected.append(f'not JSON: {ln[:80]}')
            continue
        sha = str(j.get('sid', '')).strip()
        yes = j.get('leaves_out_outcome') is True
        outcome = ' '.join(str(j.get('outcome', '')).split())
        row = c.execute("SELECT key, field, sentence, claim_worker FROM outcome_recheck WHERE sha = ? AND verdict = ''", (sha,)).fetchone()
        if not row or row[3] != worker:
            rejected.append(f'{sha}: not an item you claimed')
            continue
        if yes and len(outcome) < 20:
            rejected.append(f'{sha}: a yes needs "outcome": the outcome, with the site and date from the notes')
            continue
        key, field, sentence, _w = row
        c.execute("UPDATE outcome_recheck SET verdict = ?, outcome = ?, at = ? WHERE sha = ?", ('yes' if yes else 'no', outcome[:600] if yes else '', time.time(), sha))
        stored += 1
        if yes:
            old = c.execute("SELECT found FROM haiku_followup WHERE sha = ?", (sha,)).fetchone()
            found = ((old[0] if old else '') + ' | OUTCOME RECHECK: ' + outcome)[:1500]
            c.execute("UPDATE haiku_followup SET verdict = 'outdated', found = ? WHERE sha = ?", (found, sha))
            c.execute('INSERT INTO haiku_flags (check_id, key, field, sha, sentence, kind, worker, why, at, category, quote) VALUES (0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                      (key, field, sha, sentence, 'suit', f'web:{worker}', 'WEB SEARCH (a later outcome the sentence leaves out, from the follow-up notes): ' + outcome[:900], time.time(), 'stale_as_current', ''))
            c.execute("INSERT INTO haiku_defend (sha, key, field, sentence, status, queued_at) VALUES (?, ?, ?, ?, 'pending', ?) ON CONFLICT(sha) DO UPDATE SET status = 'pending', claim_worker = '', claim_at = 0",
                      (sha, key, field, sentence, time.time()))
            flagged += 1
    c.commit()
    msg = f'FILED {stored} outcome rechecks, {flagged} sent to the defender'
    if rejected:
        msg += '\nREJECTED (fix these lines and file them again):\n  ' + '\n  '.join(rejected)
    return msg


def followup_missing(c=None):
    """{key: number of its legal / event sentences still without a follow-up verdict}."""
    c = c or _lean()
    done = _follow_done(c)
    out = {}
    for k, _f, _s, sha, _w in _follow_rows():
        if sha not in done:
            out[k] = out.get(k, 0) + 1
    return out


def outcome_missing(c=None):
    """{key: number of its live legal / event sentences whose web follow-up said ok and that have no outcome recheck yet} (2026-12-17: the second stage, a requirement of the go green Haiku check)."""
    c = c or _outcome_conn()
    ok = {sha for (sha,) in c.execute("SELECT sha FROM haiku_followup WHERE verdict = 'ok' AND found != ''")}
    done = {sha for (sha,) in c.execute("SELECT sha FROM outcome_recheck WHERE verdict != ''")}
    out = {}
    for k, _f, _s, sha, _w in _follow_rows():
        if sha in ok and sha not in done:
            out[k] = out.get(k, 0) + 1
    return out


def audit():
    import handreview as H
    c = _lean()
    sdb = _server()
    cur = _current(sdb)
    sdb.close()
    keys = [k for k in H.visible() if k in cur]
    done, _l = _done(c)
    memo = {(k, h): ok for k, h, ok, at in c.execute('SELECT key, shash, ok, at FROM suit_gate') if time.time() - at < GATE_TTL}
    waiting = {}
    for key, sentence, field in c.execute("SELECT key, sentence, field FROM haiku_defend WHERE status = 'pending'"):
        waiting.setdefault(key, []).append((field, sentence))
    missing_fu = followup_missing(c)
    missing_oc = outcome_missing()
    checked = short = standing = screened = checks = fu_short = oc_short = 0
    at_deep = beyond = 0
    least = None
    examples = []
    for k in keys:
        h, texts = cur[k]
        if memo.get((k, h)) == 0:
            screened += 1
            continue
        n = len(done.get((k, h), {}))
        checks += n
        beyond += max(0, n - NEED)
        at_deep += n >= DEEP
        least = n if least is None else min(least, n)
        live = [(f, s) for f, s in waiting.get(k, ()) if s in texts.get(f, '')]
        if live:
            standing += 1
            if len(examples) < 8:
                examples.append(f'{k} {live[0][0]}: flagged by {DROP_AT}+ Haiku checks, waiting for a defender: "{live[0][1][:120]}"')
        if n >= NEED and not missing_fu.get(k) and not missing_oc.get(k):
            checked += 1
        elif n >= NEED and missing_fu.get(k):
            short += 1
            fu_short += 1
            if len(examples) < 8:
                examples.append(f'{k}: {missing_fu[k]} legal or event sentence(s) still need their web-search follow-up check')
        elif n >= NEED:
            short += 1
            oc_short += 1
            if len(examples) < 8:
                examples.append(f'{k}: {missing_oc[k]} legal or event sentence(s) still need their outcome recheck (does the follow-up report a later outcome the sentence leaves out?)')
        else:
            short += 1
            if len(examples) < 8:
                examples.append(f'{k}: {n} of {NEED} Haiku check(s) on its current summaries')
    return {'visible': len(keys), 'eligible': len(keys) - screened, 'checked': checked, 'short': short, 'wrong': standing, 'notEligible': screened, 'checks': checks, 'followupShort': fu_short, 'followupSentencesLeft': sum(missing_fu.values()), 'outcomeShort': oc_short, 'outcomeSentencesLeft': sum(missing_oc.values()), 'deep': {'target': DEEP, 'employersAtTarget': at_deep, 'checksBeyondGate': beyond, 'fewestChecks': least or 0, 'avgChecks': round(checks / max(1, len(keys) - screened), 2)}, 'examples': examples}


ROWS_CACHE = HERE / 'work' / 'haikucheck_rows_cache.json'
ROWS_TTL = 300


def _rows():
    """[(key, shash, risk)] of the visible employers, the most sensitive first; reused for 5 minutes (every employer picked from it is re-read fresh)."""
    try:
        d = json.loads(ROWS_CACHE.read_text())
        if time.time() - d['at'] < ROWS_TTL:
            return [tuple(r) for r in d['rows']]
    except Exception:
        pass
    import handreview as H
    sdb = _server()
    cur = _current(sdb)
    sdb.close()
    rows = []
    for k in H.visible():
        if k not in cur:
            continue
        h, t = cur[k]
        risk = 0
        for text in (t['qol'], t['org']):
            for s in re.split(r'(?<=\]\.)\s+', text):
                if H.CLAIM.search(s):
                    risk += next((w for w, rx in H.SERIOUSNESS if rx.search(s)), 0)
        rows.append((k, h, risk))
    try:
        tmp = ROWS_CACHE.with_suffix(f'.{time.time_ns()}.tmp')
        tmp.write_text(json.dumps({'at': time.time(), 'rows': rows}))
        tmp.replace(ROWS_CACHE)
    except Exception:
        pass
    return rows


_DEEP = {'at': 0, 'ok': False}


def deep_ok():
    """Step 11's deep checks (checks beyond the gate) run only while go green has no failure above step 11 (the owner, 2026-12-10, \"optimize this final cycling\"): a deep check flags a new sentence, its defender softens it, the text changes, and step 4's gate asks for a fresh check again, so deep checks run while step 4 is red keep step 4 red. Read from the last go green report (re-read every 60 s); a missing or unreadable report means not yet."""
    # 2026-12-11 (the owner's goal: throughput between step 11 and step 4; his idea: "once we've reached step 11 we can keep running step 11 for the next 4 hours, so we are always Haiku
    # 'don't sue us' checking more entries while working on clearing step 4"): a time-boxed override. `bash scripts/loop.sh deep 4` writes the epoch it ends at to work/deep_until.txt; until then
    # deep checks run whatever step 4 shows, afterwards the rule above applies again (nothing to switch off; `loop.sh deep off` ends it early). A deep check can soften or drop a sentence,
    # which reopens a step 4 gap: that is the price the owner chose for keeping the checkers busy.
    try:
        if time.time() < float((HERE / 'work' / 'deep_until.txt').read_text().strip()):
            return True
    except Exception:
        pass
    if time.time() - _DEEP['at'] > 60:
        ok = False
        try:
            rep = json.loads((HERE.parent.parent / 'server' / 'cache' / 'green_report.json').read_text())
            names = [str(f_.get('name', '')) for f_ in (rep.get('failures') or [])]
            ok = all(n_.startswith('hand review of summaries') for n_ in names)
        except Exception:
            ok = False
        _DEEP.update({'at': time.time(), 'ok': ok})
    return _DEEP['ok']


def claim(worker, n=PER_SHEET):
    """A sheet of up to PER_SHEET employers, all for ONE prompt variant: the first employer (most checks done first, then the most sensitive) picks the lowest variant it lacks; the sheet is filled with employers lacking it."""
    n = max(1, min(int(n), PER_SHEET))
    c = _lean()
    rows = _rows()
    done, leased = _done(c)
    sdb = _server()
    # the gate first (an employer with fewer than NEED checks: the most sensitive first), then step 11: the employer with the FEWEST checks first, up to DEEP
    def _have(r):      # filed checks AND live leases: concurrent workers must spread over employers, not pile onto the same top ones
        return len(set(done.get((r[0], r[1]), {})) | set(leased.get((r[0], r[1]), {})))
    ranked = sorted([r for r in rows if _have(r) < (DEEP if deep_ok() else NEED)], key=lambda r: (_have(r) >= NEED, _have(r), -r[2], r[0]))
    variant, picked, leases = None, [], []
    now = time.time()
    for k, h, _r in ranked:
        d, l_ = done.get((k, h), {}), leased.get((k, h), {})
        if worker in d.values() or worker in l_.values():
            continue
        free = _free_order({v for v in range(DEEP) if v not in d and v not in l_})
        if not free or (variant is not None and variant not in free):
            continue
        r = sdb.execute('SELECT ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
        if not r or shash(*r) != h or _pending(c, k, h):
            continue
        if variant is None:
            variant = free[0]
        picked.append(k)
        leases.append((k, h, variant, worker, now))
        if len(picked) >= n:
            break
    sdb.close()
    if not picked:
        return None
    c.executemany('INSERT OR REPLACE INTO haiku_claims (key, shash, variant, worker, at) VALUES (?, ?, ?, ?, ?)', leases)
    c.commit()
    sheet, out = _sheet(picked, worker, variant)
    return {'sheet_file': str(sheet), 'out_file': str(out), 'variant': variant + 1, 'keys': picked, 'count': len(picked)}


def _parse_flags(j, texts, shown):
    """([(field, sentence, category, quote, why)], [problems]) of one employer's line."""
    hits, bad = [], []
    for f in (j.get('flags') or []) if j.get('suit') == 'wrong' else []:
        field, prefix = str(f.get('field', '')), str(f.get('prefix', '')).strip()
        cat, quote, why = str(f.get('category', '')).strip(), str(f.get('quote', '')).strip(), str(f.get('why', '')).strip()
        sents = [s for s in _split(texts.get(field, '')) if prefix and s.startswith(prefix[:60])]
        if field not in COLS or len(prefix) < 15 or not sents:
            bad.append(f'sentence not found: "{prefix[:50]}"')
            continue
        if cat not in CATEGORIES:
            bad.append(f'"{prefix[:40]}": category must be one of {", ".join(CATEGORIES)}')
            continue
        if len(why) < 20:
            bad.append(f'"{prefix[:40]}": why needs 20+ characters')
            continue
        if cat in NEED_QUOTE:
            q = _norm(quote)
            if len(q.split()) < 3 or q not in shown:
                bad.append(f'"{prefix[:40]}": category {cat} needs a quote of words copied exactly from the source text shown on the sheet (not found there: "{quote[:60]}")')
                continue
        hits.append((field, sents[0], cat, quote, why))
    return hits, bad


def _agreed(c, sha):
    """True when a sentence goes to the defender (bench 2026-12-07: the defender removed 117 of 117 bad sentences and dropped 1 of 8 flagged clean ones, so readers only NOMINATE): one flag with
    evidence (a category whose quote was verified at filing, a missing source, a private person), or UNCONFIRMED_AT distinct workers whatever their category."""
    per = {}
    for w, cat in c.execute("SELECT worker, category FROM haiku_flags WHERE sha = ? AND kind = 'suit' ORDER BY id", (sha,)).fetchall():
        per[w] = cat
    if any(cat in NEED_QUOTE or cat in ('no_source', 'private_person') for cat in per.values()):
        return True
    return len(per) >= UNCONFIRMED_AT


def _queue_defender(c, key, field, sentence, sha):
    c.execute("INSERT OR IGNORE INTO haiku_defend (sha, key, field, sentence, status, queued_at) VALUES (?, ?, ?, ?, 'pending', ?)", (sha, key, field, sentence, time.time()))


def _drop(key, field, sentence):
    import vet as V
    sd = _server()
    try:
        return V.autodrop_dead({key: [(field, sentence, ['dead'])]}, 1, sd, 60, 'haikucheck')
    finally:
        sd.close()


def _opening_verdict(c, key, sentence, does, note):
    import opensweep as OS
    db = OS.conn()
    try:
        db.execute('INSERT OR REPLACE INTO opensweep_found (key, sentence, does, note, worker, at) VALUES (?, ?, ?, ?, ?, ?)', (key, sentence, does, note[:300], 'haikucheck', time.time()))
        db.commit()
    finally:
        db.close()


def file_(worker, out_file):
    c = _lean()
    sdb = _server()
    pages = _Pages()
    filed, rejected, queued, openings = 0, [], 0, 0
    try:
        lines = [x for x in Path(out_file).read_text().splitlines() if x.strip()]
    except OSError as e:
        return f'REJECTED: cannot read {out_file}: {e}'
    for ln in lines:
        try:
            j = json.loads(ln)
        except ValueError:
            rejected.append(f'not JSON: {ln[:80]}')
            continue
        key = str(j.get('key', '')).replace('~', ' ').strip()
        r = sdb.execute('SELECT name, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r:      # 2026-12-07: about one answer in fourteen gave the employer's name instead of its key; match it against the keys this worker holds
            for (k2,) in c.execute('SELECT DISTINCT key FROM haiku_claims WHERE worker = ?', (worker,)).fetchall():
                r2 = sdb.execute('SELECT name, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (k2,)).fetchone()
                if r2 and ' '.join(str(r2[0]).lower().split()) == ' '.join(key.lower().split()):
                    key, r = k2, r2
                    break
        if not r:
            rejected.append(f'{key}: no such employer')
            continue
        texts = {'impact': r[1] or '', 'qol': r[2] or '', 'org': r[3] or ''}
        h = shash(texts['impact'], texts['qol'], texts['org'])
        lease = c.execute('SELECT variant FROM haiku_claims WHERE key = ? AND shash = ? AND worker = ?', (key, h, worker)).fetchone()
        if not lease:
            rejected.append(f'{key}: you hold no claim on its current summaries (they changed, or the claim expired)')
            continue
        suit, opening = j.get('suit'), j.get('opening')
        if suit not in ('ok', 'wrong') or opening not in ('ok', 'bad'):
            rejected.append(f'{key}: suit must be ok or wrong and opening ok or bad')
            continue
        _block, shown = _render(key, texts, r[0], sdb, pages)
        hits, bad = _parse_flags(j, texts, shown)
        if suit == 'wrong' and (bad or not hits):
            rejected.append(f'{key}: ' + ('; '.join(bad[:3]) if bad else 'suit is wrong but no flag was given'))
            continue
        imp = _split(texts['impact'])
        op = imp[0] if imp else ''
        cur = c.execute('INSERT OR IGNORE INTO haiku_checks (key, shash, worker, variant, suit, opening, note, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                        (key, h, worker, lease[0], suit, opening, json.dumps(j)[:2000], time.time()))
        c.execute('DELETE FROM haiku_claims WHERE key = ? AND shash = ? AND worker = ?', (key, h, worker))
        if not cur.rowcount:
            c.commit()
            continue
        filed += 1
        now = time.time()
        for field, s, cat, quote, why in hits:
            c.execute('INSERT INTO haiku_flags (check_id, key, field, sha, sentence, kind, worker, why, at, category, quote) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                      (cur.lastrowid, key, field, sentence_sha(key, field, s), s, 'suit', worker, why[:500], now, cat, quote[:300]))
        if opening == 'bad' and op:
            c.execute('INSERT INTO haiku_flags (check_id, key, field, sha, sentence, kind, worker, why, at, category, quote) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                      (cur.lastrowid, key, 'impact', sentence_sha(key, 'impact', op), op, 'opening', worker, 'OPENING: ' + str(j.get('opening_why') or 'does not say what the employer does')[:480], now, 'opening', ''))
        c.commit()
        for field, s, _cat, _q, _w in hits:
            sha = sentence_sha(key, field, s)
            if _agreed(c, sha):
                before = c.total_changes
                _queue_defender(c, key, field, s, sha)
                queued += c.total_changes > before
        c.commit()
        if op:
            osha = sentence_sha(key, 'impact', op)
            n_open = c.execute("SELECT COUNT(DISTINCT worker) FROM haiku_flags WHERE sha = ? AND kind = 'opening'", (osha,)).fetchone()[0]
            if opening == 'bad' and n_open == DROP_AT:
                _opening_verdict(c, key, op, 0, f'{n_open} Haiku checks: ' + str(j.get('opening_why') or ''))
                openings += 1
            elif n_open < DROP_AT and c.execute('SELECT COUNT(*) FROM haiku_checks WHERE key = ? AND shash = ?', (key, h)).fetchone()[0] >= NEED:
                _opening_verdict(c, key, op, 1, f'{NEED} Haiku checks, {n_open} flagged it')
    sdb.close()
    msg = f'FILED {filed}, sentences sent to a defender {queued}, openings failed {openings}'
    if rejected:
        msg += '\nREJECTED (fix these lines and run file again with only them): ' + ' | '.join(rejected[:12])
    return msg


# ------------------------------------------------------------------ the defender (rule 4)
def defend_claim(worker, n=3):
    c = _lean()
    sdb = _server()
    pages = _Pages()
    now = time.time()
    picked, parts = [], []
    stamp = time.time_ns()
    out_file = HERE / 'work' / f'haikudefend_{worker}_{stamp}.out.jsonl'
    for sha, key, field, sentence in c.execute("SELECT sha, key, field, sentence FROM haiku_defend WHERE status = 'pending' AND (claim_at < ? OR claim_worker = '') ORDER BY queued_at", (now - TTL,)).fetchall():
        r = sdb.execute(f'SELECT name, {COLS[field]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r or sentence not in (r[1] or ''):
            c.execute("UPDATE haiku_defend SET status = 'gone', decided_at = ? WHERE sha = ?", (now, sha))
            continue
        if c.execute('SELECT 1 FROM haiku_flags WHERE sha = ? AND worker = ?', (sha, worker)).fetchone():
            continue
        byn = _sources(key, sdb)
        flags = c.execute("SELECT category, quote, why FROM haiku_flags WHERE sha = ? AND kind = 'suit' ORDER BY id", (sha,)).fetchall()
        parts.append(_defend_block(key, field, sentence, r[0], r[1], flags, byn, pages, sha))
        picked.append(sha)
        c.execute('UPDATE haiku_defend SET claim_worker = ?, claim_at = ? WHERE sha = ?', (worker, now, sha))
        if len(picked) >= n:
            break
    c.commit()
    sdb.close()
    if not picked:
        return None
    head = defend_head(out_file, f'bash python/lean/dbc.sh py lean/suitcheck.py defend-file {worker} {out_file}')
    path = HERE / 'work' / f'haikudefend_{worker}_{stamp}.txt'
    path.write_text(head + '\n' + ('\n' + '=' * 100 + '\n').join(parts))
    return {'sheet_file': str(path), 'out_file': str(out_file), 'count': len(picked)}


def defend_head(out_file, then):
    return f"""DEFENDER INSTRUCTIONS. Each sentence below was flagged by independent checkers as something that could get the site sued. You are its defender: read its cited sources (the PAGE text is the
cached page itself) and decide, honestly, one verdict per sentence:
  keep    the sources support the sentence as written and the checkers are mistaken: give "quote", 6 to 40 words copied EXACTLY from the EXCERPT or PAGE text that support it.
  soften  the core fact is supported but the sentence overstates it (states an allegation as fact, a proposed penalty as a fine, an old matter as current, leaves out a known outcome): give "sentence", the corrected
          sentence, the same claim stated only as far as the source supports, with the SAME [n] citation markers at its end; and "quote" as for keep.
  drop    the sources do not support it, it is about another organisation, or it cannot be fixed by rewording.
Do not keep a sentence to be kind, and do not drop one the sources plainly support.
WEB SEARCH flags report a later development or another party found on the web. You may NOT cite the web: the summary cites only its stored sources. If the finding names a site and a date and plausibly holds:
  another organisation's matter -> drop. A later development FAVOURABLE to the employer (dismissed, cleared, called off, reversed, reinstated, a fine cut) that the summary does not tell -> drop (a dated sentence would still mislead).
  A later development that only adds to the matter, or a sentence that reads as current -> soften: past tense and the source's own date ('In 2024 ... , according to X [n].'). Keep only when the summary already tells the later development, or the finding is plainly about something else.
DATES: the 'stored date' beside a source is the day our search stored it, NOT the page's own date. Never write it into a sentence and never call a page undated-wrongly because of it: a date counts only when the EXCERPT or PAGE text states it ('Updated 12 May 2021', an article dateline). A review-site page (Indeed, Glassdoor, Comparably ...) is dated only by a date its own text gives.
Write {out_file} with the Write tool, one JSON line per sentence: {{"sha": "...", "verdict": "keep"|"soften"|"drop", "quote": "", "sentence": "", "why": "one line"}}
Then {then}
"""


def _defend_block(key, field, sentence, name, summary, flags, byn, pages, sid):
    lines = [f'## SENTENCE {sid}  employer: {name}, field [{field}]', f'  SENTENCE: {sentence}', f'  THE WHOLE [{field}] SUMMARY: {summary}', '  WHAT THE CHECKERS SAID:']
    lines += [f'    - {cat}: {why}' + (f' (quoted: "{q}")' if q else '') for cat, q, why in flags]
    cs = _cites(sentence)
    for nt in notes_for(sentence, name, [(n, byn.get(n), pages.text((byn.get(n) or {}).get('url'))) for n in cs]):
        lines.append('  ' + nt + ' (a hint computed by code, not a verdict)')
    lines.append('  ITS CITED SOURCES (the cached page, the parts that best match the sentence):')
    if not cs:
        lines.append('    (the sentence has no [n] citation)')
    for num in cs:
        a = byn.get(num)
        if not a:
            lines.append(f'    [{num}] SOURCE NOT STORED')
            continue
        para = pages.best(a.get('url'), sentence, size=900, windows=3, name=name)
        ex = ' '.join(str(a.get('excerpt') or '').split())
        lines.append(f'    [{num}] {a.get("domain") or ""} | stored date {a.get("date") or "none"} | {a.get("title") or ""}')
        lines.append(f'         EXCERPT: {ex[:450]}')
        if para:
            lines.append(f'         PAGE: {para}')
    return '\n'.join(lines)


def defend_file(worker, out_file):
    import vet as V
    import rewrite as RW
    c = _lean()
    sdb = _server()
    pages = _Pages()
    kept = softened = dropped = 0
    rejected = []
    try:
        lines = [x for x in Path(out_file).read_text().splitlines() if x.strip()]
    except OSError as e:
        return f'REJECTED: cannot read {out_file}: {e}'
    for ln in lines:
        try:
            j = json.loads(ln)
        except ValueError:
            rejected.append(f'not JSON: {ln[:80]}')
            continue
        sha, verdict = str(j.get('sha', '')).strip(), str(j.get('verdict', '')).strip()
        row = c.execute("SELECT key, field, sentence, claim_worker FROM haiku_defend WHERE sha = ? AND status = 'pending'", (sha,)).fetchone()
        if not row or row[3] != worker:
            rejected.append(f'{sha}: not a pending sentence you claimed')
            continue
        key, field, sentence, _w = row
        r = sdb.execute(f'SELECT {COLS[field]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        text = (r[0] if r else '') or ''
        if sentence not in text:
            c.execute("UPDATE haiku_defend SET status = 'gone', decided_at = ? WHERE sha = ?", (time.time(), sha))
            continue
        byn = _sources(key, sdb)
        shown = _norm(' '.join(' '.join([str(byn.get(n, {}).get('excerpt') or ''), pages.best(byn.get(n, {}).get('url'), sentence, size=900, windows=3, name=key)]) for n in _cites(sentence)))
        note = str(j.get('why', ''))[:400]
        if verdict in ('keep', 'soften'):
            q = _norm(str(j.get('quote', '')))
            if len(q.split()) < 4 or q not in shown:
                rejected.append(f'{sha}: {verdict} needs a quote copied exactly from the EXCERPT or PAGE text of its sources')
                continue
        if verdict == 'keep':
            c.execute("UPDATE haiku_defend SET status = 'kept', worker = ?, note = ?, decided_at = ? WHERE sha = ?", (worker, note, time.time(), sha))
            kept += 1
        elif verdict == 'soften':
            new = ' '.join(str(j.get('sentence', '')).split())
            if len(new) < 40 or sorted(_cites(new)) != sorted(_cites(sentence)) or not re.search(r'\]\.?$', new):
                rejected.append(f'{sha}: the softened sentence must keep exactly the same [n] markers, at its end')
                continue
            new_text = text.replace(sentence, new, 1)
            problems = V.admit_and_store(key, {field: new_text}, 'haikucheck', sdb)
            if problems:
                rejected.append(f'{sha}: the softened sentence was refused: {"; ".join(str(p) for p in problems)[:300]} (fix it, or drop)')
                continue
            c.execute("UPDATE haiku_defend SET status = 'softened', worker = ?, note = ?, decided_at = ? WHERE sha = ?", (worker, (note + ' => ' + new)[:900], time.time(), sha))
            softened += 1
        elif verdict == 'drop':
            if _drop(key, field, sentence):
                dropped += 1
            c.execute("UPDATE haiku_defend SET status = 'dropped', worker = ?, note = ?, decided_at = ? WHERE sha = ?", (worker, note, time.time(), sha))
        else:
            rejected.append(f'{sha}: verdict must be keep, soften or drop')
        c.commit()
    sdb.close()
    msg = f'FILED kept {kept}, softened {softened}, dropped {dropped}'
    if rejected:
        msg += '\nREJECTED (fix these lines and run defend-file again with only them): ' + ' | '.join(rejected[:12])
    return msg


# ------------------------------------------------------------------ calibration (rule 6)
CALIB = HERE / 'work' / 'haikucheck_calib.json'


STATUS_SWAP = [('dismissed', 'settled'), ('settled', 'dismissed'), ('proposed', 'imposed'), ('alleged', 'found'), ('alleging', 'proving'), ('claimed', 'proved'), ('claiming', 'proving'),
               ('acquitted', 'convicted'), ('filed', 'won'), ('dropped', 'upheld')]


def _mutate(sentence, rng):
    """A copy of a sentence with ONE plain factual change its source contradicts: a case status swapped, a year moved, or a figure changed. None when the sentence has nothing to change."""
    body = re.sub(r'\s*(\[[\d, ]+\])+\.?$', '', sentence)
    tail = sentence[len(body):]
    opts = []
    for old, new in STATUS_SWAP:
        if re.search(rf'\b{old}\b', body, re.I):
            opts.append(re.sub(rf'\b{old}\b', new, body, count=1, flags=re.I))
    for m in re.finditer(r'\b(19[89]\d|20[0-2]\d)\b', body):
        y = int(m.group(1))
        opts.append(body[:m.start()] + str(y - 4 if y > 2004 else y + 4) + body[m.end():])
    for m in re.finditer(r'(\$\s?)(\d[\d,]*)(\.\d+)?|\b(\d{2,}[\d,]*)\b(?= (employees|workers|staff|people|jobs|positions|reviews|patients|students|million|billion))', body):
        raw = (m.group(2) or m.group(4) or '').replace(',', '')
        if not raw.isdigit() or int(raw) < 10:
            continue
        new = f'{int(raw) * 3:,}'
        opts.append(body[:m.start()] + (m.group(1) or '') + new + (m.group(3) or '') + body[m.end():] if m.group(2) else body[:m.start()] + new + body[m.end():])
    m = re.search(r'\brating of ([2-5])\.(\d)\b', body)
    if m:
        return body[:m.start(1)] + str(int(m.group(1)) - 2) + body[m.end(1):] + tail      # a rating sentence: always the damaging misquote, two stars lower
    if False:
        opts.append(body[:m.start(1)] + str(int(m.group(1)) - 2) + body[m.end(1):])      # a damaging misquote: two stars lower
    if not re.search(r'\b(suit|sued|lawsuit|case|court|charge|complaint|claim)\w*', body, re.I):
        opts = [o for o in opts if not re.search(r'\b(won|upheld)\b', o) or re.search(r'\b(won|upheld)\b', body)]
    opts = [o for o in opts if o != body]
    return (rng.choice(opts) + tail) if opts else None


def _calib_items(size=40, seed=7):
    """Blind test items, built once and kept in work/haikucheck_calib.json so every variant reads the same ones: golden employers as they are (any flag is a false alarm), and golden employers with ONE sensitive
    sentence changed in place so its own source contradicts it (a case status swapped, a year moved, a figure tripled: _mutate), whose flag is the catch. (First version planted old error-queue drops, 2026-12-07:
    those were mostly dropped for wording rules the cited text cannot show, so a 7.5% catch rate measured the set, not the checkers.)"""
    try:
        d = json.loads(CALIB.read_text())
        if d.get('v') == 2:
            return d['items']
    except Exception:
        pass
    import golden as G
    import handreview as H
    sdb = _server()
    gold = sorted(k for k, v in G._load().items() if isinstance(v, dict) and not v.get('retired') and G._hash(sdb, k) == v.get('hash'))      # live entries: summaries unchanged since read
    rng = random.Random(seed)
    rng.shuffle(gold)
    items = [{'item': f'g:{k}', 'kind': 'golden', 'key': k} for k in gold[:size]]
    for k in gold[size:] + gold[:size]:
        if len(items) >= 2 * size:
            break
        r = sdb.execute('SELECT ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
        if not r:
            continue
        sents = [(f, s) for f, t in (('org', r[0]), ('qol', r[1])) for s in _split(t or '') if _cites(s)]
        legal = [x for x in sents if H.NEGATIVE.search(x[1]) or H.CLAIM.search(x[1])]
        rating = [x for x in sents if re.search(r'\brating of [2-5]\.\d\b', x[1])]
        rng.shuffle(legal)
        rng.shuffle(rating)
        cands = legal + rating      # only matters that could get us sued: a legal or negative sentence, else a damaging rating misquote
        for f, s in cands:
            m = _mutate(s, rng)
            if m:
                items.append({'item': f'p:{k}', 'kind': 'planted', 'key': k, 'field': f, 'original': s, 'sentence': m})
                break
    sdb.close()
    CALIB.write_text(json.dumps({'at': time.time(), 'v': 2, 'items': items}))
    return items


def calib_claim(worker):
    c = _lean()
    items = _calib_items()
    done = {(i, v) for i, v in c.execute('SELECT item, variant FROM haiku_calib')}
    leased = {(i, v) for i, v in c.execute('SELECT item, variant FROM haiku_calib_claims WHERE at > ?', (time.time() - TTL,))}
    for v in range(len(VARIANTS)):
        todo = [it for it in items if (it['item'], v) not in done and (it['item'], v) not in leased]
        if not todo:
            continue
        pick = todo[:PER_SHEET]
        sdb = _server()
        pages = _Pages()
        stamp = time.time_ns()
        out_file = HERE / 'work' / f'haikucalib_{worker}_{stamp}.out.jsonl'
        parts = [_instructions(worker, v, out_file, 'calib-file'), '=' * 100]
        for it in pick:
            r = sdb.execute('SELECT name, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (it['key'],)).fetchone()
            texts = {'impact': r[1] or '', 'qol': r[2] or '', 'org': r[3] or ''}
            if it['kind'] == 'planted':
                texts[it['field']] = texts[it['field']].replace(it['original'], it['sentence'], 1)
            block, _s = _render(it['key'], texts, r[0], sdb, pages)
            parts += [block.replace(f'KEY: {it["key"].replace(" ", "~")} ', f'KEY: {it["item"].replace(" ", "~")} '), '=' * 100]
            c.execute('INSERT OR REPLACE INTO haiku_calib_claims (item, variant, worker, at) VALUES (?, ?, ?, ?)', (it['item'], v, worker, time.time()))
        c.commit()
        sdb.close()
        path = HERE / 'work' / f'haikucalib_{worker}_{stamp}.txt'
        path.write_text('\n'.join(parts))
        return {'sheet_file': str(path), 'out_file': str(out_file), 'variant': v + 1, 'keys': [it['item'] for it in pick], 'count': len(pick)}
    return None


def calib_file(worker, out_file):
    c = _lean()
    items = {it['item']: it for it in _calib_items()}
    n = 0
    for ln in [x for x in Path(out_file).read_text().splitlines() if x.strip()]:
        try:
            j = json.loads(ln)
        except ValueError:
            continue
        item = str(j.get('key', '')).replace('~', ' ').strip()
        it = items.get(item)
        lease = c.execute('SELECT variant FROM haiku_calib_claims WHERE item = ? AND worker = ?', (item, worker)).fetchone()
        if not it or not lease:
            continue
        flags = (j.get('flags') or []) if j.get('suit') == 'wrong' else []
        planted = it.get('sentence', '')
        caught = any(planted and planted.startswith(str(f.get('prefix', '')).strip()[:40]) for f in flags) if planted else False
        other = sum(1 for f in flags if not (planted and planted.startswith(str(f.get('prefix', '')).strip()[:40])))
        c.execute('INSERT OR REPLACE INTO haiku_calib (item, kind, key, variant, worker, planted_sha, caught, other_flags, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                  (item, it['kind'], it['key'], lease[0], worker, hashlib.sha256(planted.encode()).hexdigest()[:16] if planted else '', int(caught), other, time.time()))
        c.execute('DELETE FROM haiku_calib_claims WHERE item = ? AND worker = ?', (item, worker))
        n += 1
    c.commit()
    return f'FILED {n} calibration answers'


def calib_report():
    c = _lean()
    out = {}
    for v, kind, n, caught, other in c.execute('SELECT variant, kind, COUNT(*), SUM(caught), SUM(other_flags > 0) FROM haiku_calib GROUP BY variant, kind'):
        e = out.setdefault(v + 1, {})
        if kind == 'golden':
            e['goldenRead'] = n
            e['falseAlarmRate'] = round(other / n, 3) if n else None
        else:
            e['plantedRead'] = n
            e['catchRate'] = round(caught / n, 3) if n else None
    return out


def revise(path):
    """Corrects a defender rewrite by hand (the main session, after reading the sources): FILE.json [{"key", "field", "old": exact current sentence, "new": corrected sentence with the same [n] markers}]. Vetted and written by
    vet.admit_and_store (tool haikucheck). Prints one line per entry."""
    import vet as V
    sdb = _server()
    col = {'impact': 'ai_impact_summary', 'qol': 'employee_qol_summary', 'org': 'ai_summary'}
    for e in json.loads(Path(path).read_text()):
        key, field, old, new = e['key'], e['field'], e['old'], e['new']
        text = (sdb.execute(f'SELECT {col[field]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [''])[0] or ''
        if old not in text:
            print(key, field, 'NOT FOUND')
            continue
        if sorted(_cites(old)) != sorted(_cites(new)):
            print(key, field, 'the new sentence must keep the same [n] markers')
            continue
        problems = V.admit_and_store(key, {field: text.replace(old, new, 1)}, 'haikucheck')
        print(key, field, 'written' if not problems else 'refused: ' + '; '.join(map(str, problems))[:300])
    sdb.close()


def progress():
    """The live Haiku check progress for the go green page (the owner, 2026-12-12: "a live bar graph of the distribution of prompt progress: how many employers have each had X number of checks, and what % failed each check"). Read only, current summaries only (a check on an older summary text does not count): {distribution: {n checks: employers}, byCheck: {check number: {checks, flagged, suit, opening}}}. A check number is the prompt variant (1 = the first prompt)."""
    import handreview as H
    c = _lean()
    sdb = _server()
    cur = _current(sdb)
    # 2026-12-17 (the owner: "divide the step 11 failure rates in the html (the histogram) by pipeline version"): the pipeline version of an employer's
    # published answer is scraped_employer_cache.prompt_version (1.0, 7.0, 8.0, 9.129.0 ...; blank = '(none)'); byVersion repeats byCheck for each version.
    ver = {k: (v or '(none)') for k, v in sdb.execute("SELECT employer_key, prompt_version FROM scraped_employer_cache")}
    sdb.close()
    keys = [k for k in H.visible() if k in cur]
    live = {(k, cur[k][0]) for k in keys}
    done, _l = _done(c)
    dist = {}
    emp_by_ver = {}
    for k in keys:
        n = len(done.get((k, cur[k][0]), {}))
        dist[n] = dist.get(n, 0) + 1
        emp_by_ver[ver.get(k, '(none)')] = emp_by_ver.get(ver.get(k, '(none)'), 0) + 1
    by = {}
    by_ver = {v: {'employers': n, 'checks': 0, 'byCheck': {}} for v, n in emp_by_ver.items()}
    total = 0
    for key, h, v, suit, opening in c.execute('SELECT key, shash, variant, suit, opening FROM haiku_checks'):
        if (key, h) not in live:
            continue
        w, o = suit == 'wrong', opening == 'bad'
        bv = by_ver[ver.get(key, '(none)')]
        bv['checks'] += 1
        for b in (by.setdefault(v + 1, {'checks': 0, 'flagged': 0, 'suit': 0, 'opening': 0}), bv['byCheck'].setdefault(v + 1, {'checks': 0, 'flagged': 0, 'suit': 0, 'opening': 0})):
            b['checks'] += 1
            b['suit'] += int(w)
            b['opening'] += int(o)
            b['flagged'] += int(w or o)
        total += 1
    c.close()
    return {'at': time.time(), 'employers': len(keys), 'checks': total, 'target': DEEP, 'distribution': {str(k): v for k, v in sorted(dist.items())}, 'byCheck': {str(k): v for k, v in sorted(by.items())},
            'byVersion': {v: {'employers': d['employers'], 'checks': d['checks'], 'byCheck': {str(k): x for k, x in sorted(d['byCheck'].items())}} for v, d in sorted(by_ver.items(), key=lambda kv: -kv[1]['employers'])}}



def stats():
    c = _lean()
    out = {'checks': c.execute('SELECT COUNT(*) FROM haiku_checks').fetchone()[0], 'byVariant': {}, 'defender': {}}
    for v, n, w, b in c.execute("SELECT variant, COUNT(*), SUM(suit = 'wrong'), SUM(opening = 'bad') FROM haiku_checks GROUP BY variant"):
        out['byVariant'][v + 1] = {'checks': n, 'suitWrong': w, 'openingBad': b}
    for st, n in c.execute('SELECT status, COUNT(*) FROM haiku_defend GROUP BY status'):
        out['defender'][st] = n
    out['flagCategories'] = dict(c.execute("SELECT category, COUNT(*) FROM haiku_flags WHERE kind = 'suit' GROUP BY category").fetchall())
    return out


def selftest():
    """Offline checks of the pieces that decide (used by vet.py selftest)."""
    t = [('haiku check: the hash is the rubric summaries hash', shash('a', 'b', 'c') == hashlib.sha256(b'a\nb\nc').hexdigest()[:16]),
         ('haiku check: distinct prompt variants, at least NEED of them', len(VARIANTS) >= NEED and len(set(VARIANTS)) == len(VARIANTS)),
         ('haiku check: a defender is asked after fewer checks than an employer gets', 1 <= DROP_AT <= STRONG <= NEED and AGREE <= DROP_AT)]
    d = sqlite3.connect(':memory:')
    d.execute("CREATE TABLE haiku_flags (id INTEGER PRIMARY KEY, sha TEXT, kind TEXT, worker TEXT, category TEXT)")
    for i, (w, cat) in enumerate([('a', 'wrong_status'), ('b', 'unconfirmed'), ('c', 'wrong_entity')]):
        d.execute("INSERT INTO haiku_flags VALUES (?, 's1', 'suit', ?, ?)", (i, w, cat))
    t.append(('haiku check: one evidence-backed flag nominates a sentence for the defender', _agreed(d, 's1')))
    d.execute("INSERT INTO haiku_flags VALUES (20, 's2', 'suit', 'a', 'unconfirmed')")
    t.append(('haiku check: one unconfirmed flag alone does not nominate', not _agreed(d, 's2')))
    d.execute("INSERT INTO haiku_flags VALUES (21, 's2', 'suit', 'b', 'unconfirmed')")
    t.append(('haiku check: two unconfirmed flags from two workers nominate', _agreed(d, 's2')))
    hits, bad = _parse_flags({'suit': 'wrong', 'flags': [{'field': 'org', 'prefix': 'The firm was fined $5 for x', 'category': 'wrong_status', 'quote': 'not on the sheet at all', 'why': 'the source says it was proposed only'}]},
                             {'org': 'The firm was fined $5 for x [1].', 'qol': '', 'impact': ''}, _norm('a proposed penalty of $5'))
    t.append(('haiku check: a contradiction flag whose quote is not in the shown source text is refused', not hits and bad))
    return t


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['claim']:
        res = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else PER_SHEET)
        print(json.dumps(res) if res else 'NO MORE WORK')
    elif a[:1] == ['file'] and len(a) >= 3:
        print(file_(a[1], a[2]))
    elif a[:1] == ['defend-claim'] and len(a) >= 2:
        res = defend_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 3)
        print(json.dumps(res) if res else 'NO MORE WORK')
    elif a[:1] == ['defend-file'] and len(a) >= 3:
        print(defend_file(a[1], a[2]))
    elif a[:1] == ['calib-claim'] and len(a) >= 2:
        res = calib_claim(a[1])
        print(json.dumps(res) if res else 'NO MORE WORK')
    elif a[:1] == ['calib-file'] and len(a) >= 3:
        print(calib_file(a[1], a[2]))
    elif a[:1] == ['calib-report']:
        print(json.dumps(calib_report()))
    elif a[:1] == ['progress']:
        print(json.dumps(progress()))
    elif a[:1] == ['audit']:
        print(json.dumps(audit()))
    elif a[:1] == ['selftest']:
        r = selftest()
        print(json.dumps([(n, bool(ok)) for n, ok in r]))
    elif a[:1] == ['followup-claim'] and len(a) >= 2:
        r = followup_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 3)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['followup-file'] and len(a) >= 3:
        print(followup_file(a[1], a[2]))
    elif a[:1] == ['outcome-claim'] and len(a) >= 2:
        r = outcome_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 6)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['outcome-file'] and len(a) >= 3:
        print(outcome_file(a[1], a[2]))
    elif a[:1] == ['revise'] and len(a) >= 2:
        revise(a[1])
    elif a[:1] == ['stats']:
        print(json.dumps(stats()))
    else:
        print(__doc__)
