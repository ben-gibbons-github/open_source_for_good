"""Go green step 4 rules for the SOURCE of a lawsuit, layoff, breach or death sentence (2026-12-03, from the Haiku and Sonnet 'source' failures: lawsuit_haiku.py failures). Three findings, read by style_rules.findings:
  badsrc            every source the claim cites is a law-firm / claim-lead page, a vendor's marketing blog, a forum, a social post, a petition or an unlisted tracker or data-page aggregator (not a court, regulator, recognised
                    outlet or the employer's own statement): the sentence is dropped by the pull.
  trackerunlabelled every source is a tracker on tracker_sites.json but the sentence does not say what it is (the owner, 2026-12-02: a layoff tracker or breach-listing site counts only when the sentence names it as one).
  splitsrc          the sentence names ONE outlet ('according to a dallasnews.com page [73][74]') but a figure in it (a count, an amount) is in none of that outlet's cited pages and is in another cited page: the attribution
                    is wrong for that part of the claim.
All three need the stored sources, so they only fire for an employer whose search results are stored. A pure function of the sentence and its cited sources; nothing is fetched."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
RULES = ('badsrc', 'trackerunlabelled', 'splitsrc')

# Hosts that are not a court, regulator, recognised outlet or the employer's own statement. Each was read in a failing claim of the 2026-12-03 failure list (law-firm solicitation, a vendor's own blog, a forum thread,
# a social post, an advocacy petition, a scraped breach / layoff aggregator that is not on tracker_sites.json, a newspaper's scraped 'data.<paper>.com' WARN copy).
BAD_HOSTS = set('''jdsupra.com hunton.com msdlegal.com claimdepot.com databreachclassactions.com openclassactions.com am-i-exposed.com classaction.org
paubox.com rankiteo.com blog.rankiteo.com news.ycombinator.com actionnetwork.org x.com twitter.com reddit.com facebook.com
galaxywarden.com othaa.com uslayoffradar.com darkwebinformer.com interviewpal.com csidb.net newsbreak.com particlenews.com nationgraph.com cypro.co.uk'''.split())
BAD_HOST_RX = re.compile(r'^data\.[a-z0-9-]+\.(?:com|net)$')      # data.usatoday.com, data.coloradoan.com, data.heraldnews.com: a paper's scraped copy of state WARN or breach listings
LABEL = re.compile(r'\b(?:tracker|trackers|tracking sites?|tracking|layoff history|history page|layoff checker|checker|aggregator|listing|listings|database|register|registry|directory|index|feed|leak[- ]site|data page|warn (?:notice )?(?:list|data|page|record))\b', re.I)
OUTLET = re.compile(r"according to (?:an?|the|its|their)?\s*([A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,3}?|[a-z0-9-]+(?:\.[a-z0-9-]+)+)\s+(?:report|article|story|page|release|opinion|docket|notice|filing|news|piece)")
FIGURE = re.compile(r'\$\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?(?=\s*(?:%|percent|million|billion|employees|workers|staff|jobs|positions|people|patients|residents|records|teachers|nurses|students|individuals|members|roles|layoffs|texans|residents)\b)', re.I)
SECOND_VOICE = re.compile(r'\b(?:says|said|reports?|reported|lists|listed|listing|states|notes|records|shows|tracker|according to|a \w+ (?:page|article|report|post|piece)|an? [A-Z]\w+ (?:page|article|report))\b|\b[A-Z][a-zA-Z]+ (?:reports|says|said|notes|puts|counts|gives)\b')
_TRACKERS = {}


def _host(src):
    try:
        h = (urlsplit(str(src.get('url') or '')).hostname or str(src.get('domain') or '')).lower()
    except ValueError:
        h = str(src.get('domain') or '').lower()
    return re.sub(r'^www\.', '', h)


def _in(host, hosts):
    return any(host == h or host.endswith('.' + h) for h in hosts)


def _tracker_hosts():
    if not _TRACKERS:
        try:
            t = json.loads((HERE / 'tracker_sites.json').read_text())
        except (OSError, ValueError):
            t = {}
        _TRACKERS['all'] = set(t.get('layoff', [])) | set(t.get('breach', []))
    return _TRACKERS['all']


def _bad(host):
    return _in(host, BAD_HOSTS) or bool(BAD_HOST_RX.match(host))


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage'))


def _norm(t):
    return re.sub(r'[^a-z0-9.]+', ' ', t.lower().replace(',', ''))


def findings(sents, sources, add, cites, strip_cites, is_claim):
    """sents {field: [sentence]}; cites(s) -> the cited numbers; is_claim(field, sentence) -> a lawsuit / layoff / breach / death claim."""
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = cites(s)
            cited = [sources[n] for n in nums if n in sources]
            if not cited or len(cited) != len(nums) or not is_claim(f, s):
                continue
            p = strip_cites(s)
            hosts = [_host(c) for c in cited]
            # The owner, 2026-12-03 (popup): a newspaper's WARN / breach listing page (data.<paper>.com) is kept when the sentence says what it is (LABEL); only an unlabelled one is a bad source.
            if all((_in(h, BAD_HOSTS) or (bool(BAD_HOST_RX.match(h)) and not LABEL.search(p))) for h in hosts):
                add('badsrc', (f, s))
                continue
            if all(_in(h, _tracker_hosts()) for h in hosts) and not LABEL.search(p):
                add('trackerunlabelled', (f, s))
                continue
            om = OUTLET.search(p)
            if om and len(cited) >= 2 and not SECOND_VOICE.search(p[:om.start()] + ' ' + p[om.end():]):      # a second source named in the sentence ("..., and a BBC report says ...") owns its part
                toks = [t for t in _norm(om.group(1)).split() if len(t) >= 3 and t not in ('the', 'and', 'court', 'news', 'times', 'post', 'local', 'com', 'org', 'www')]
                if not toks:
                    continue
                named = [c for c in cited if any(t in _norm(str(c.get('domain') or '') + ' ' + str(c.get('url') or '') + ' ' + str(c.get('title') or '')) for t in toks)]
                other = [c for c in cited if c not in named]
                if not named or not other:
                    continue
                ntext, otext = _norm(' '.join(_text(c) for c in named)), _norm(' '.join(_text(c) for c in other))
                for fg in FIGURE.findall(p):
                    d = re.sub(r'[^\d.]', '', fg)
                    if len(d) < 2 or re.fullmatch(r'(?:19|20)\d\d', d):
                        continue
                    pat = r'(?<![\d.])' + re.escape(d) + r'(?!\d)'
                    if not re.search(pat, ntext) and re.search(pat, otext):
                        add('splitsrc', (f, s, fg))
                        break
