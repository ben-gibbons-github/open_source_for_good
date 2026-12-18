"""Which source pages list MANY stories (the owner, 2026-12-02: "treat a claim from a page listing many stories as unverified unless the story itself is cited"). One definition, used by the style rule that refuses and drops
such claims (style_rules.py, finding listingsrc) and by the coverage checks, which never ask for a fact that could only be added that way."""
import re

# A page that LISTS many stories (a tag, category, topic or numbered results page): its stored excerpt mixes stories, so a line of it may belong to another organisation (Geisinger was given Walgreens' layoffs). The owner,
# 2026-12-02: "treat a claim from a page listing many stories as unverified unless the story itself is cited". Registers and databases (courts, government, violation trackers) are records, not story lists.
_DATABASE = re.compile(r'\.gov(?:/|:|$)|\.gov\.|violationtracker|courtlistener|justia|govinfo|govdelivery|breach(?:es)?/list|findlaw|casemine|law\.cornell', re.I)


def listing_page(url):
    from urllib.parse import urlsplit
    u = str(url or '')
    if not u or _DATABASE.search(u):
        return False
    try:
        x = urlsplit(u)
    except ValueError:
        return False
    path = x.path.rstrip('/')
    last = path.rsplit('/', 1)[-1]
    if last.count('-') >= 5 or (re.search(r'\.(?:html?|pdf|aspx|php)$', last, re.I) and last.count('-') >= 3):      # a long slug is one story
        return False
    if re.search(r'(?:^|/)(?:tag|tags|category|categories|taxonomy)/[^/]+(?:/[^/]+)?(?:/page/\d+)?$', path, re.I) or re.search(r'(?:^|/)(?:topic|topics)/[^/]+(?:/page/\d+)?$', path, re.I):
        return True
    if re.search(r'enterprise-taxonomy|-topic/[^/]+$|-archives?$|(?:^|/)archives?/(?:category|tag|topic)/', path, re.I):
        return True
    return bool(re.search(r'(?:^|&)(?:page|pg)=\d+', x.query, re.I)) and not re.search(r'(?:^|&)(?:id|story|article)=', x.query, re.I)
