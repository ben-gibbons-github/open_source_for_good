"""Step 4 CANDIDATE rule (2026-12-04, the step 5 fleet): namesake_gov_release.
  namesake_gov_release  a lawsuit / settlement / enforcement / penalty sentence whose cited sources include a government, court or regulator page (or a press release) that names an organisation whose name is a SHORTER form of
                        the employer's name (it lacks a distinguishing word of the employer's name: 'Gwinnett College' for Georgia Gwinnett College) and no cited stored source holds the employer's full name: a likely namesake.
                        Skipped when the sentence states a relation (parent, campus, formerly ...). Stored source text only.
Owned by one rule-building agent; findings() is called through style_rules._plug_run('fconf'). CANDIDATES never pull or refuse until accepted and listed in RULES."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ()      # ACCEPTED rule ids of this module (go green pulls their sentences)
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
LEGAL = re.compile(r"\b(lawsuits?|sued|sues|settle\w*|agreed to (?:resolve|pay)|resolve[sd]?|consent (?:decree|order)|fined|fines?|penalt\w+|enforcement|violat\w+|alleg\w+|charged|indict\w+|plead\w*|convict\w+|investigat\w+|complaint|litigation|judgment|injunction)\b", re.I)
GOVHOST = re.compile(r"(?:^|\.)(?:justice\.gov|[a-z0-9-]+\.gov|[a-z0-9-]+\.gov\.[a-z]{2}|courtlistener\.com|law\.justia\.com|casetext\.com|[a-z0-9-]+\.uscourts\.gov|sec\.gov|ftc\.gov|eeoc\.gov|osha\.gov)$")
WEAK = {"utility", "utilities", "corporate", "government", "gov", "public", "department", "dept", "office", "board", "district", "city", "county", "fiscal", "court", "human", "services", "service", "children", "childrens", "mental", "behavioral", "social", "education", "authority", "borough", "unit", "consolidated", "community", "independent", "metropolitan", "external", "fulltime", "full", "time", "regional", "international", "global", "worldwide", "usa", "america", "inc", "llc", "dc", "ky", "tn", "fl", "ca", "ny", "tx", "nyc", "state", "sciences", "science", "med", "university", "universities", "institute", "technology", "technologies", "tech", "companies", "company", "enterprises", "entities", "systems"}
RELATION = re.compile(r"\b(parent|subsidiar\w+|division|unit of|affiliate\w*|part of|owned by|operated by|campus|member of|dba|doing business as|formerly|renamed|now known as|also known as|known as|trading as|sister|branch|merged)\b", re.I)


def _tok(s):
    import entity_rules as E
    return E._tokens(s)


def _host(c):
    h = str(c.get('domain') or '') or str(c.get('url') or '')
    return re.sub(r'^www\.', '', re.sub(r'^https?://', '', h.lower()).split('/')[0])


def namesake(sentence, name, cited):
    import entity_rules as E
    if not cited or not LEGAL.search(sentence) or RELATION.search(sentence):
        return ''
    if not any(GOVHOST.search(_host(c)) or re.search(r'press release|justice\.gov', str(c.get('title') or '') + str(c.get('url') or ''), re.I) for c in cited):
        return ''
    st = " ".join(_tok(sentence))
    blob = E._blob(cited)
    blob_t = ' '.join(_tok(blob))
    for alt in [a for a in re.split(r'\s*\|\s*', name or '') if a.strip()]:
        emp = _tok(re.sub(r'\([^)]*\)', ' ', alt))
        es = set(emp)
        ed = [t for t in emp if t not in E.GENERIC and len(t) > 1]
        if " ".join(emp) not in st:
            continue      # the sentence itself must name the employer in full (that is the claim a shorter-named page cannot support)
        if len(ed) < 2 or ' '.join(emp) in blob_t:
            return ''
        for m in E.ORG.finditer(blob):
            ph = [t for t in _tok(m.group(1))]
            ps = set(ph)
            if not ps or not ps < es or len(ph) < 2:
                continue
            if [t for t in ph] != [t for t in emp if t in ps]:
                continue      # same words, same order, contiguous subset of the employer's name
            shared = [t for t in ph if t in ed]
            missing = [t for t in ed if t not in ps and t not in WEAK and len(t) >= 4 and t.isalpha()]
            if shared and missing:
                return m.group(1)
    return ''


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    for f, ss in sents.items():
        for s in ss:
            try:
                nums = [int(x) for g in re.findall(r'\[[\d,\s]+\]', s) for x in re.findall(r'\d+', g)]
                cited = [sources[n] for n in dict.fromkeys(nums) if n in sources]
                if namesake(CITE.sub('', s), name, cited):
                    add('namesake_gov_release', (f, s))
            except Exception:
                continue


def selftest():
    src = {'domain': 'justice.gov', 'title': 'Gwinnett College Agrees To Resolve Alleged Violations Of The ADA', 'excerpt': 'Gwinnett College agreed to resolve'}
    assert namesake('In 2015, Georgia Gwinnett College agreed to resolve claimed violations of the ADA', 'Georgia Gwinnett College', [src])
    assert not namesake('In 2015, Georgia Gwinnett College agreed to resolve claimed violations of the ADA', 'Georgia Gwinnett College', [dict(src, excerpt=src['excerpt'] + ' Georgia Gwinnett College')])
    print('ok')


if __name__ == '__main__':
    if sys.argv[1:] == ['selftest']:
        selftest()
