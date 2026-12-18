"""Which sites employer research may use: the user's rule (2026-10-03), the same for search results as for our own
scraping, whoever fetched the page: "I don't care if it's legal, if it's against TOS, it's not ethical & it should be
dropped", "for all research / searches".

A search result's page is used only when all of these hold (ScrapingPolicy.md, "Employer research"):
- its site's robots.txt lets our crawler fetch it (our group, else "*"), and its Content-Signal doesn't say ai-input=no
  or search=no (search_first.RobotsSignals);
- its robots.txt doesn't block any AI crawler by name from it (AI_CRAWLERS: a site that turns GPTBot or ClaudeBot away
  doesn't want its pages in AI prompts, whichever crawler a search provider used);
- its site is allowed: the site's terms were read and say nothing against our use. A site is blocked when its terms forbid
  bots or data mining, limit use to personal or non-commercial use, require permission to copy, or forbid use with AI
  (the job-page check's categories, plus AI clauses); terms that ask permission only beyond what copyright law allows are
  kept, as decided for job pages on 2026-09-28. A site nobody has checked yet is pending, and pending sites are left out.

Decisions live in two files, read by this module and by the server (server/src/searching/scorecard/ResearchSites.ts):
- server/data/research-sites.json, checked in: reviewed decisions, each with the clause it rests on, the terms page, the
  date and who decided ('claude' or 'owner'). These override the automatic check.
- server/cache/research_sites_auto.json: the automatic check (`npm run researchSites -- check` in server/), which reads
  each site's robots.txt and the terms page its homepage links, with our crawler. It blocks on its own (a wrong block only
  costs evidence); a site it clears or can't read stays pending until Claude reads its terms (the owner's choice,
  2026-10-03: "Let's have things fall through directly to you", no model reader). `npm run researchSites -- queue` lists
  them, busiest first.

    python3 python/research_sites.py site glassdoor.com      # a site's decision and why
    python3 python/research_sites.py purge [--dry-run]       # strip blocked sites' text from the research caches
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
# The switch (the owner's call, 2026-10-03, later the same day): "it's fine if we use the snippets in our search as long
# as we're not scraping the original pages even if those original pages have terms of service that block our use. I want
# to keep this as a flag we can turn on & off but for now, I think it's fine." Off (the default), research keeps search
# results whatever their sites' terms or robots.txt say about AI crawlers (only a Content-Signal ai-input=no or search=no
# keeps a page out, as before), published answers keep their sources, and nothing is purged; the summaries must still be
# in the model's own words, linking back (search_first.py, scorecard.py). On (RESEARCH_SITE_RULES=on in the environment
# or server/.env), everything below applies.
SWITCH = 'RESEARCH_SITE_RULES'
DECISIONS = REPO / 'server' / 'data' / 'research-sites.json'
AUTO = REPO / 'server' / 'cache' / 'research_sites_auto.json'

# AI crawlers, by the product token sites name in robots.txt (lowercase; a version after "/" is ignored). A robots.txt
# group naming one of them and disallowing a page means the site doesn't want that page used by AI.
AI_CRAWLERS = (
    'gptbot', 'chatgpt-user', 'chatgpt-agent', 'oai-searchbot', 'claudebot', 'claude-web', 'claude-user', 'claude-searchbot',
    'anthropic-ai', 'google-extended', 'google-cloudvertexbot', 'gemini-deep-research', 'google-agent', 'ccbot',
    'perplexitybot', 'perplexity-user', 'perplexity', 'cohere-ai', 'cohere-training-data-crawler', 'cohere', 'bytespider',
    'applebot-extended', 'amazonbot', 'meta-externalagent', 'meta-externalfetcher', 'facebookbot', 'diffbot', 'youbot',
    'shapbot', 'exabot', 'exasearchbot', 'linkupbot', 'deepseekbot', 'grokbot', 'xai-grok', 'grok-deepsearch', 'ai2bot',
    'ai2bot-dolma', 'pangubot', 'timpibot', 'img2dataset', 'omgilibot', 'omgili', 'imagesiftbot', 'duckassistbot',
    'mistralai-user', 'kangaroo bot', 'webzio-extended', 'iaskspider', 'velenpublicwebcrawler', 'friendlycrawler',
    'icc-crawler', 'crawlspace', 'sidetrade indexer bot', 'brightbot', 'tiktokspider', 'novaact', 'manus-user',
)
VERDICTS = ('allow', 'block')


def enforced():
    """Whether the site rules apply (SWITCH in the environment, else server/.env: on, true, yes or 1)."""
    import os
    value = os.environ.get(SWITCH)
    if value is None:
        env_file = REPO / 'server' / '.env'
        if env_file.exists():
            for line in env_file.read_text().split('\n'):
                match = re.match(rf'\s*{SWITCH}\s*=\s*(.*?)\s*$', line)
                if match:
                    value = match.group(1).strip().strip('"').strip("'")
    return (value or '').strip().lower() in ('on', 'true', 'yes', '1')


def blocked(url_or_host):
    """Whether research may not use this page's site: its decision is block and the rules are on."""
    return enforced() and sites().blocked(url_or_host)


def host_of(url_or_host):
    """A page's or domain's host, lowercase, without "www."."""
    text = (url_or_host or '').strip().lower()
    host = urlparse(text).netloc if '//' in text else text.split('/')[0]
    return host.split('@')[-1].split(':')[0].removeprefix('www.')


def _load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


class Sites:
    """The decisions, read once. decision(host) -> ('allow' | 'block' | 'pending', why)."""

    def __init__(self, decisions=DECISIONS, auto=AUTO):
        data = _load(decisions)
        self.reviewed = {host_of(h): entry for h, entry in (data.get('sites') or {}).items()}
        self.patterns = [(re.compile(p['match'], re.I), p) for p in data.get('patterns') or []]
        self.auto = {host_of(h): entry for h, entry in (_load(auto).get('sites') or {}).items()}

    def _reviewed(self, host):
        # The host, then each parent domain (law.justia.com, justia.com), then the patterns (every Glassdoor domain).
        parts = host.split('.')
        for i in range(len(parts) - 1):
            entry = self.reviewed.get('.'.join(parts[i:]))
            if entry:
                return entry
        return next((entry for pattern, entry in self.patterns if pattern.search(host)), None)

    def decision(self, url_or_host):
        host = host_of(url_or_host)
        if not host:
            return 'block', 'no address'
        entry = self._reviewed(host)
        if entry and entry.get('decision') in VERDICTS:
            return entry['decision'], f"{entry.get('by', 'reviewed')}: {entry.get('reason') or entry.get('clause') or ''}".strip()
        auto = self.auto.get(host)
        if auto and auto.get('verdict') == 'block':
            return 'block', f"automatic check: {auto.get('reason', '')}"
        return 'pending', f"automatic check: {auto.get('verdict')}" if auto else 'not checked yet'

    def allowed(self, url_or_host):
        return self.decision(url_or_host)[0] == 'allow'

    def blocked(self, url_or_host):
        return self.decision(url_or_host)[0] == 'block'


_SITES = None


def sites():
    """The decisions as on disk when first asked (a long run reads them once)."""
    global _SITES
    if _SITES is None:
        _SITES = Sites()
    return _SITES


def robots_groups(text):
    """[(agents, [(allow, path)])] for a robots.txt: each group's user agents (lowercase, without versions) and rules."""
    groups, current, in_agents = [], None, False
    for raw in (text or '').splitlines():
        line = raw.split('#', 1)[0].strip()
        if ':' not in line:
            continue
        field, value = [part.strip() for part in line.split(':', 1)]
        field = field.lower()
        if field == 'user-agent':
            if not in_agents or current is None:
                current = ([], [])
                groups.append(current)
            current[0].append(value.lower().split('/')[0].strip())
            in_agents = True
            continue
        in_agents = False
        if current is not None and field in ('allow', 'disallow') and (value or field == 'allow'):
            current[1].append((field == 'allow', value))
    return groups


def rule_matches(pattern, path):
    """robots.txt matching: a rule matches a path's start ("*" any run, a final "$" the end)."""
    anchored = pattern.endswith('$')
    regex = '^' + re.escape(pattern[:-1] if anchored else pattern).replace(r'\*', '.*') + ('$' if anchored else '')
    return re.match(regex, path) is not None


def rules_allow(rules, path):
    """Whether rules allow a path: the longest matching rule wins, allow on ties; no match allows."""
    best = None
    for allow, rule_path in rules:
        if rule_path and rule_matches(rule_path, path):
            if best is None or len(rule_path) > len(best[1]) or (len(rule_path) == len(best[1]) and allow and not best[0]):
                best = (allow, rule_path)
    return best[0] if best else True


def ai_rules(text):
    """{ai crawler: [(allow, path)]} for the groups that name one (a crawler named twice gets both groups' rules)."""
    out = {}
    for agents, rules in robots_groups(text):
        for agent in agents:
            if agent in AI_CRAWLERS:
                out.setdefault(agent, []).extend(rules)
    return out


def ai_blocked_by(rules_by_agent, path):
    """The first AI crawler a robots.txt names and keeps away from this path, or None."""
    return next((agent for agent, rules in sorted((rules_by_agent or {}).items()) if not rules_allow(rules, path)), None)


# ── Purging blocked sites' text ───────────────────────────────────────────────────────────────────
SEARCH_CACHE = REPO / 'server' / 'cache' / 'ai_batch' / 'research' / 'search_cache'
REMOVED = "(text removed: this site's terms or robots.txt don't allow our use)"


def purge_search_cache(dry_run=False, log=print):
    """Removes blocked sites' results from the search caches (pending sites stay: they may be allowed once reviewed)."""
    for path in sorted(SEARCH_CACHE.glob('*.jsonl')):
        lines, removed, kept_lines = path.read_text().splitlines(), 0, []
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                kept_lines.append(line)
                continue
            results = record.get('results') or []
            keep = [r for r in results if not blocked(r.get('url', ''))]
            removed += len(results) - len(keep)
            if len(keep) != len(results):
                record['results'] = keep
                record['purged'] = record.get('purged', 0) + len(results) - len(keep)
            kept_lines.append(json.dumps(record))
        log(f'{path.name}: {removed} results from blocked sites{" (dry run)" if dry_run else " removed"}')
        if removed and not dry_run:
            tmp = path.with_suffix('.jsonl.tmp')
            tmp.write_text('\n'.join(kept_lines) + '\n')
            tmp.replace(path)


EVIDENCE_LINE = re.compile(r'^(\[\d+\]\s+(\S+?)(?:,\s*\d{4}-\d{2}-\d{2})?:\s*)(.*?)((?:\s+<https?://[^>\s]+>)?)$')


def purge_prompt(prompt):
    """A prompt with each blocked site's evidence text replaced by REMOVED (its number, site and address stay, so the
    answers citing it can still be told apart): (prompt, how many items)."""
    count, out = 0, []
    start = (prompt or '').find('## Research evidence')
    if start < 0:
        return prompt, 0
    for line in prompt[start:].split('\n'):
        match = EVIDENCE_LINE.match(line)
        if match and match.group(3) != REMOVED:
            url = (match.group(4) or '').strip().strip('<>')
            if blocked(url or match.group(2)):
                line, count = f'{match.group(1)}{REMOVED}{match.group(4)}', count + 1
        out.append(line)
    return prompt[:start] + '\n'.join(out), count


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'site' and len(sys.argv) > 2:
        for host in sys.argv[2:]:
            verdict, why = sites().decision(host)
            print(f'{host_of(host)}: {verdict} ({why})')
    elif command == 'purge':
        if not enforced() and '--dry-run' not in sys.argv:
            raise SystemExit(f'The site rules are off ({SWITCH}): nothing is purged while snippets may be used.')
        purge_search_cache(dry_run='--dry-run' in sys.argv)
        if '--dry-run' not in sys.argv:   # the search database keeps a copy of every search (python/search_db): purge it too
            sys.path.insert(0, str(REPO / 'python' / 'search_db'))
            import search_db
            search_db.purge(blocked)
    else:
        raise SystemExit(__doc__)
