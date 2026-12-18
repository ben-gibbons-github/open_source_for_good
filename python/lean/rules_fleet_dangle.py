"""Step 4 CANDIDATE rule (2026-12-04, step 5 fleet): rating_other_org.
rating_other_org  a review-site RATING sentence (a rating / sub-rating / stars / score / out of 5 with a number) whose cited sources are all review-site pages (kununu, Indeed, Glassdoor, Comparably, AmbitionBox, Trustpilot, Google) titled for a DIFFERENT organisation: the employer name has 2+ distinctive words, the page title holds at most half of them (a company sharing only a word, e.g. 'die Bayerische als Arbeitgeber' for 'Bayerische Krebsgesellschaft e.V.'). Stored sources only.
Owned by ONE rule-building agent; findings() is called through style_rules._plug_run('fdang')."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ()      # ACCEPTED rule ids of this module (go green pulls their sentences)
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
REVIEW_HOST = re.compile(r'kununu', re.I)
ORGTITLE = re.compile(r'(?:als Arbeitgeber|Erfahrungen|Bewertungen)', re.I)
RATING = re.compile(r'\b(?:rating|ratings|sub-ratings?|rated|stars?|score|scores|out of 5)\b', re.I)
NUM = re.compile(r'\b\d(?:[.,]\d)?\b')
STOP = set('e v ev gmbh ag se kg ug mbh inc llc ltd plc corp corporation company co the die der das und and of for de la le el group holding holdings foundation association society limited gesellschaft verein sa srl bv nv pty'.split())


GENERIC = set("international university technologies technology solutions services systems healthcare industries enterprises partners consulting management insurance financial communications engineering manufacturing education institute community national american associates department hospital".split())


def _tokens(s):
    return [t for t in re.findall(r'[a-zäöüßéèêáàíóúñç]+', (s or '').lower()) if len(t) > 2 and t not in STOP]


def _stem(t):
    return t[:6]


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    ntok = list(dict.fromkeys(_tokens(re.split(r'\s+[-–—]\s+', name or '', maxsplit=1)[0])))      # 2026-12-15: only the name before a " - descriptive tail" (Melius Therapie GmbH - Praxis für Logopädie ...): the tail's words never sit in a review-site title
    if len(ntok) < 2:
        return
    for f, ss in sents.items():
        for s in ss:
            try:
                if not (RATING.search(s) and NUM.search(s)):
                    continue
                nums = cites(s) if cites else []
                cited = [sources.get(n) for n in dict.fromkeys(nums)]
                if not nums or any(c is None for c in cited):
                    continue
                if not all(REVIEW_HOST.search(str(c.get('host') or c.get('domain') or c.get('url') or '')) for c in cited):
                    continue
                ok = True
                for c in cited:
                    title = str(c.get('title') or '')
                    tt = {_stem(t) for t in _tokens(title)}
                    hit = [t for t in ntok if _stem(t) in tt]
                    miss = [t for t in ntok if _stem(t) not in tt and len(t) >= 9 and t not in GENERIC]
                    if not (ORGTITLE.search(title) and hit and miss and len(hit) * 2 <= len(ntok)):
                        ok = False
                        break
                if ok:
                    add('rating_other_org', (f, s))
            except Exception:
                continue
