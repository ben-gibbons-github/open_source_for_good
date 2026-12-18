"""Which sentences the Haiku and Sonnet double-check pools may be given (the owner, 2026-12-02: "sentences that fail another test are not shown to the haiku or sonnet double check pool"). A sentence that
already fails something is going to be rewritten, so checking it is wasted: it gets its checks as the new sentence it becomes. Only the CLAIMS use this; go green's own tests are unchanged, so a blocked sentence
stays red there until the other failure is fixed.

Fails another test = (a) an automated checker or the case log already failed it, or a code-decidable lawsuit rule does (cleanup.failing_lawsuit_shas), unless the main session exempted that sentence;
(b) the sentence rules flag it (cleanup.kinds_of: method, unhelpful, definitive, reference, rule book, dead source); (c) a step 5 style rule flags it. "Not yet swept / not yet judged" is missing work, not a failure."""
import re
import sqlite3

import lean_db as L


def _norm(s):
    return re.sub(r'\s+', ' ', s or '').strip()[:160]


class Blocker:
    """One claim's view: built once, then asked about each candidate (sha, key, field, sentence)."""

    def __init__(self, sdb):
        import cleanup as C
        import lawsuits as W
        self.C, self.W, self.sdb = C, W, sdb
        # the checker and case-log failures by direct query. NOT cleanup.failing_lawsuit_shas(): it runs the whole lawsuit-rules audit (21 s of CPU) and every claim paid for it, which throttled both checking pools
        self.failed = set()
        _f = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        try:
            for q in ('SELECT sha FROM lawsuit_haiku WHERE applies = 0 OR attributed = 0 OR reputable = 0 GROUP BY sha HAVING COUNT(DISTINCT worker) >= 1', 'SELECT DISTINCT sha FROM lawsuit_checks WHERE applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0', 'SELECT sha FROM lawsuit_cases WHERE employer_in_parties = 0'):
                self.failed |= {r[0] for r in _f.execute(q)}
        finally:
            _f.close()
        db = sqlite3.connect(f'file:{L.HERE / "scan_ledger.sqlite"}?mode=ro', uri=True, timeout=60)      # flag_exemptions lives in scan_ledger.sqlite (scan_ledger.exempt_sentence writes it), never in lean.sqlite
        try:
            self.exempt = {(k, _norm(s)) for k, s in db.execute('SELECT key, sentence FROM flag_exemptions')} if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'flag_exemptions'").fetchone() else set()
        finally:
            db.close()
        try:
            self.dead = C.dead_urls(sdb)
        except Exception:
            self.dead = set()
        self._emp = {}

    def _employer(self, key):
        if key not in self._emp:
            import factcheck as F
            import style_rules as SR
            texts = F.summaries(self.sdb, key)
            flagged = set()
            for rule, items in SR.findings(texts, SR.locale_for(key), SR.sources_of(key), SR._name_of(key)).items():
                if 'unswept' in rule or 'unjudged' in rule:
                    continue
                for it in items:
                    flagged |= {x for x in it if isinstance(x, str) and len(x) > 25} if isinstance(it, (tuple, list)) else set()
            src, _ = F.live_sources_of(self.sdb, key)
            dead_nums = {int(a.get('n') or 0) for a in src if a.get('url') in self.dead} | self.C.bad_item_nums(key)
            self._emp[key] = (flagged, dead_nums)
        return self._emp[key]

    def blocks(self, sha, key, field, sentence):
        if (key, _norm(sentence)) in self.exempt:
            return False
        if sha in self.failed:
            return True
        try:
            flagged, dead_nums = self._employer(key)
            return sentence in flagged or bool(self.C.kinds_of(sentence, dead_nums))
        except Exception:
            return False      # a rule that cannot run must not hide a sentence from its checkers


def pick(sdb, rows, n):
    """The first n rows of (sha, key, field, sentence) that fail nothing else, in the order given."""
    b = Blocker(sdb)
    out = []
    for r in rows:
        if not b.blocks(*r[:4]):
            out.append(r)
            if len(out) >= n:
                break
    return out
