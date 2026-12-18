// Employers' own terms, as linked from their job pages. A career site's footer often links the
// employer's terms of use or legal notice; when those forbid bots, limit the site's content to
// personal, non-commercial use, or require permission to reproduce it, we leave the employer out
// (ScrapingPolicy.md). Wording that asks permission only for uses beyond what copyright law allows
// restates the law and forbids nothing it allows, so those employers are kept (the site owner's
// decision, 2026-09-28). Clauses are found by pattern, so each verdict keeps the clause it rests on:
// `npm run pageSignals -- report` lists them, and EMPLOYER_TERMS_OVERRIDES (SourceCompliance.ts)
// corrects a misreading.

export type TermsCategory =
  /** Forbids robots, scrapers or other automated access to the site or its content. */
  | 'bots'
  /** The site's content is for personal, non-commercial use only. */
  | 'non-commercial'
  /** Copying or republishing the content needs the owner's permission. */
  | 'reproduction'
  /**
   * Permission is needed only beyond what copyright law allows (common in German and Swiss imprints):
   * it restates the law, so the employer is kept.
   */
  | 'reproduction-beyond-law';

export interface TermsFinding {
  category: TermsCategory;
  clause: string;
}

/** What a finding means for the employer's jobs: left out, or kept (with the wording on record when it only restates the law). */
export function verdictFor(finding: TermsFinding | null): 'block' | 'within-law' | 'clear' {
  if (!finding) return 'clear';
  return finding.category === 'reproduction-beyond-law' ? 'within-law' : 'block';
}

// ── Links to terms ──────────────────────────────────────────────────────────

const TERMS_LINK = /terms|conditions|legal|nutzungsbedingungen|\bagb\b|mentions[- ]l[ée]gales|conditions g[ée]n[ée]rales|condiciones|aviso[- ]legal|t[ée]rminos|imprint|impressum|colofon|disclaimer|gebruiksvoorwaarden/i;
const NOT_TERMS = /privacy|cookie|datenschutz|confidentialit|privacidad|eeo\b|equal[- ]opportunit|pay[- ]transparency|accessib|modern[- ]slavery|investor|whistle|e-?verify|right[- ]to[- ]work|know[- ]your[- ]rights|supplier|shipping|cargo|tariff|purchase|sales[- ]terms|terms[- ]of[- ](sale|purchase)/i;
// Third parties' terms that pages link for embedded players, sign-in or legal notices: not the employer's.
const THIRD_PARTY_DOMAINS = [
  'google.com', 'youtube.com', 'vimeo.com', 'linkedin.com', 'facebook.com', 'twitter.com', 'x.com', 'instagram.com', 'tiktok.com',
  'glassdoor.com', 'indeed.com', 'apple.com', 'microsoft.com', 'adobe.com', 'onetrust.com', 'cookiebot.com', 'cloudflare.com',
  'hcaptcha.com', 'recaptcha.net', 'eeoc.gov', 'dol.gov', 'e-verify.gov', 'uscis.gov', 'justice.gov', 'ftc.gov',
];
// Vendors' customer agreements linked from their job pages, reviewed once in terms/SourceTerms.ts.
const REVIEWED_VENDOR_TERMS = ['https://admin.applicantpro.com/terms', 'https://www.applicantpro.com/terms'];

function onDomain(host: string, domain: string): boolean {
  return host === domain || host.endsWith(`.${domain}`);
}

/** Links on a job page to the site's terms of use or legal notice (at most six). */
export function extractTermsLinks(html: string, pageUrl: string): Array<{ href: string; label: string }> {
  const links = new Map<string, { href: string; label: string }>();
  for (const match of html.matchAll(/<a\b[^<>]*?href\s*=\s*["']([^"'#]+)["'][^<>]*>([\s\S]{0,300}?)<\/a>/gi)) {
    const label = match[2].replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim().slice(0, 80);
    let url: URL;
    try {
      url = new URL(match[1].replace(/&amp;/g, '&'), pageUrl);
    } catch {
      continue;
    }
    if (!/^https?:$/.test(url.protocol)) continue;
    const text = `${url.pathname} ${label}`;
    if (!TERMS_LINK.test(text)) continue;
    // A privacy or cookie page isn't terms, unless the link itself says it covers the terms too.
    if (NOT_TERMS.test(text) && !/terms|condition|nutzungsbedingungen|\bagb\b/i.test(label)) continue;
    const host = url.hostname.toLowerCase();
    if (THIRD_PARTY_DOMAINS.some((domain) => onDomain(host, domain))) continue;
    url.hash = '';
    const href = url.href;
    if (REVIEWED_VENDOR_TERMS.some((prefix) => href.startsWith(prefix)) || href === pageUrl) continue;
    if (!links.has(href)) links.set(href, { href, label });
  }
  return [...links.values()].slice(0, 6);
}

// ── Clauses ─────────────────────────────────────────────────────────────────

const BOT_WORDS = /\b(?:robots?|spiders?|spidering|scrap(?:e|es|ed|ers?|ing)|screen[- ]?scrap\w*|database scraping|crawlers?|crawling|data[- ]mining|harvest(?:ing)?|bots?|automated (?:means|devices?|systems?|programs?|software|tools?|scripts?|process(?:es)?|methodolog\w*|technolog\w*|quer(?:y|ies)|access)|automatic (?:means|devices?|scripts?|programs?)|Roboter|automatisierte\w*|moyens automatis\w*|robots? d'indexation|extracci\w+ automati\w*)\b/i;
const PROHIBITION = /\b(?:not|no|never|prohibit\w*|forbid\w*|shall not|must not|may not|agree not|refrain|without (?:the |our |its )?(?:prior |express |written )|unauthori[sz]ed|untersagt|verboten|nicht|interdit\w*|prohib\w*|niet)\b/i;
const SITE_OBJECT = /\b(?:site|website|web site|sites|service|services|content|data|information|pages?|materials?|portal|platform|properties|webseite|inhalte?|daten|contenu|donn[ée]es|contenido|datos)\b/i;
// Sentences about what the site does itself, or about harmful uploads, not about visitors' tools.
const NOT_A_VISITOR_RULE = /\b(?:we|our) (?:may |also |will )?(?:use|collect|obtain|employ|process)\b|cookies?|pixel|web beacons?|automated decision|profiling|decision[- ]making|chat ?bots?|virus(?:es)?|worms?|trojan|spam/i;
// Harvesting people's details (a privacy rule) rather than the site's content.
const HARVEST_PEOPLE = /(?:e-?mail address|personal (?:data|information)|information about (?:other )?users|user information|contact information)/i;

const NON_COMMERCIAL = /personal,?\s+(?:and\s+)?(?:informational,?\s+(?:and\s+)?)?non-?commercial|non-?commercial,?\s+personal|solely for (?:your )?(?:own )?personal,? (?:use|purposes)|for (?:your )?(?:own )?personal use only|personal use only|ausschlie(?:ß|ss)lich (?:für|zum) (?:den )?(?:privaten|persönlichen)|nur (?:für|zum) (?:den )?(?:privaten|persönlichen) (?:Gebrauch|Zweck)|usage (?:strictement )?(?:personnel|privé)|uso personal y no comercial/i;
// ...as a limit on how the site may be used, not (say) a definition of who counts as a consumer.
const LIMITS_USE = /\b(?:only|solely|exclusively|limited to|for your|may (?:be )?(?:print|download|cop|use|view|access)\w*|permit\w*|licen[cs]e\w*|grant\w*|ausschlie(?:ß|ss)lich|nur|uniquement|exclusivamente)\b/i;

const COPY_WORDS = /\b(?:reproduc\w*|republi\w*|redistribut\w*|cop(?:y|ies|ying|ied)|duplicat\w*|vervielfältig\w*|kopier\w*|verbreit\w*|reproduire|reproducci\w*)\b/i;
const PERMISSION = /\b(?:permission|consent|approval|authori[sz]ation|approbation|zustimmung|genehmigung|einwilligung|erlaubnis|autorisation|autorizaci\w*|consentimiento|toestemming)\b/i;
const REQUIRED = /\b(?:requir\w*|need\w*|without|not|unless|except|bedürf\w*|bedarf|erforder\w*|ohne|nécessit\w*|sans|sin|prior|vorherig\w*|préalable)\b/i;
// "You may not copy", and "you are not allowed to modify, copy..." (7-Eleven, 2026-10-10).
const MAY_NOT_COPY = /\b(?:(?:may|shall|must|will|agree(?: to)?|do)\s+not|(?:are|is)\s+not\s+(?:allowed|permitted|authori[sz]ed)\s+to)\b[^.;]{0,80}?\b(?:cop(?:y|ies)|reproduce|republish|redistribute)\b/i;
// Copying rules about people's data, a contract's confidential information or what users may post,
// not the site's own content.
const ABOUT_OTHER_THINGS = /personal (?:data|information)|your data|privacy|confidential|user content|\bnot\s+(?:to\s+)?(?:post|upload|submit)\b/i;
// The same thing said as "unless the law allows it": "Unless expressly permitted by law (§ 44a et seq. of the
// copyright law), every form of utilizing, reproducing or processing works ... requires the prior consent".
const WITHIN_LAW = new RegExp([
  /(?:outside|beyond) (?:of )?(?:the )?(?:scope|limits|boundaries|bounds) of (?:the )?(?:applicable )?(?:copyright|law)/,
  /\b(?:unless|except (?:as|where|to the extent)|save (?:as|where)) (?:otherwise )?(?:expressly |explicitly )?(?:permitted|allowed|authori[sz]ed) by (?:(?:the )?applicable )?(?:law|statute)/,
  /§\s*44a\b/,
  /au(?:ß|ss)erhalb der (?:Grenzen|Schranken) des Urheberrecht/,
  /\b(?:soweit|sofern) (?:nicht )?(?:gesetzlich|vom Gesetz|durch Gesetz) (?:nicht )?(?:anders |ausdrücklich )?(?:zugelassen|erlaubt|gestattet)/,
  /au-delà des (?:limites|exceptions)|fuera de los l[ií]mites/,
].map((part) => part.source).join('|'), 'i');

const ENUMERATED = /^\(?(?:[a-z]|[ivx]{1,4}|\d{1,2})[).]\s/i;
const SENTENCE_BREAK = /(?<=[.;!?])(?<!\b(?:et seq|seqq|e\.g|i\.e|etc|cf|vs|no|nr|abs|art|sec|ff|bzw|z\.b|u\.a|vgl|gem|inkl|ca)\.)\s+/i;

/**
 * The document's sentences, each with what introduces it when it's a list item ("You agree not to:"
 * followed by "• use any robot, spider...", or "...does not include: (a) ...; (d) use of any robots"),
 * since the item alone doesn't say "not".
 */
function sentences(text: string): Array<{ sentence: string; leadIn: string }> {
  const found: Array<{ sentence: string; leadIn: string }> = [];
  let leadIn = '';
  for (const rawLine of text.split('\n')) {
    const isListItem = /^\s*[•·\-–*]\s+/.test(rawLine);
    const line = rawLine.replace(/^\s*[•·\-–*]\s+/, '').trim();
    let inlineLeadIn = '';
    // Not after abbreviations: "(§ 44a et seq. of the copyright law)" is one sentence.
    for (const part of line.split(SENTENCE_BREAK).map((piece) => piece.trim())) {
      const itemLeadIn = isListItem ? leadIn : ENUMERATED.test(part) ? inlineLeadIn : '';
      if (part.length >= 20) found.push({ sentence: part, leadIn: itemLeadIn });
      const colon = part.lastIndexOf(':');
      if (colon >= 0) inlineLeadIn = part.slice(Math.max(0, colon - 200), colon + 1);
    }
    // The end of the introducing line ("...You may not:"), however short its last sentence.
    if (!isListItem && line) leadIn = line.slice(-200);
  }
  return found;
}

function quote(sentence: string): string {
  return sentence.length > 400 ? `${sentence.slice(0, 397)}...` : sentence;
}

function sentenceCategory(sentence: string, leadIn: string): TermsCategory | null {
  const withLeadIn = leadIn ? `${leadIn} ${sentence}` : sentence;
  if (BOT_WORDS.test(sentence) && PROHIBITION.test(withLeadIn) && SITE_OBJECT.test(withLeadIn) && !NOT_A_VISITOR_RULE.test(sentence)) {
    const botWords = [...sentence.matchAll(new RegExp(BOT_WORDS.source, 'gi'))].map((match) => match[0].toLowerCase());
    const onlyHarvest = botWords.every((word) => word.startsWith('harvest'));
    if (!onlyHarvest || !HARVEST_PEOPLE.test(sentence)) return 'bots';
  }
  if (NON_COMMERCIAL.test(sentence) && LIMITS_USE.test(sentence)) return 'non-commercial';
  if (COPY_WORDS.test(sentence) && !ABOUT_OTHER_THINGS.test(sentence)) {
    const needsPermission = PERMISSION.test(sentence) && REQUIRED.test(sentence);
    if (needsPermission || (MAY_NOT_COPY.test(withLeadIn) && SITE_OBJECT.test(withLeadIn))) {
      return WITHIN_LAW.test(sentence) ? 'reproduction-beyond-law' : 'reproduction';
    }
  }
  return null;
}

/** The document's sentences with their list lead-ins (for readers outside this module: the research sites' check). */
export function termsSentences(text: string): Array<{ sentence: string; leadIn: string }> {
  return sentences(text);
}

const RANK: Record<TermsCategory, number> = { bots: 0, 'non-commercial': 1, reproduction: 2, 'reproduction-beyond-law': 3 };

/** The strongest restriction a terms document states, with the clause that states it; null when none. */
export function classifyTermsText(text: string): TermsFinding | null {
  let best: TermsFinding | null = null;
  for (const { sentence, leadIn } of sentences(text)) {
    const category = sentenceCategory(sentence, leadIn);
    if (!category || (best && RANK[category] >= RANK[best.category])) continue;
    best = { category, clause: quote(leadIn && !PROHIBITION.test(sentence) ? `${leadIn} ${sentence}` : sentence) };
    if (category === 'bots') break;
  }
  return best;
}

// ── Employers ───────────────────────────────────────────────────────────────

// Hosts that serve many employers' job pages: the path's first segment names the employer...
const PATH_SCOPED_HOSTS = new Set([
  'boards.greenhouse.io', 'job-boards.greenhouse.io', 'boards.eu.greenhouse.io', 'job-boards.eu.greenhouse.io', 'jobs.lever.co',
  'jobs.eu.lever.co', 'jobs.ashbyhq.com', 'apply.workable.com', 'jobs.jobvite.com', 'careers.pageuppeople.com', 'myjobs.adp.com',
]);
// ...a query parameter does...
const QUERY_SCOPED_HOSTS: Record<string, string[]> = {
  'workforcenow.adp.com': ['cid'],
  'sjobs.brassring.com': ['partnerid', 'siteid'],
};
// ...or only the company name does. Every other host is the employer's own (a tenant subdomain or its site).
const COMPANY_SCOPED_HOSTS = new Set(['recruiting.paylocity.com', 'jobs.workable.com', 'www.bne.cl', 'www.edjoin.org']);

function normalizeCompany(name: string): string {
  return name.trim().toLowerCase().replace(/\s+/g, ' ');
}

/**
 * Which employer a job belongs to, as far as its terms go: its source plus the part of its job page's
 * URL that names the employer. Null when the job has no usable page URL.
 */
export function employerKeyFor(componentName: string, sourceUrl: string, companyName: string): { key: string; host: string } | null {
  let url: URL;
  try {
    url = new URL(sourceUrl);
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase();
  let scope = '';
  if (PATH_SCOPED_HOSTS.has(host)) scope = (url.pathname.split('/').find(Boolean) ?? '').toLowerCase();
  else if (QUERY_SCOPED_HOSTS[host]) scope = QUERY_SCOPED_HOSTS[host].map((name) => url.searchParams.get(name) ?? url.searchParams.get(name.toUpperCase()) ?? '').join('/');
  else if (COMPANY_SCOPED_HOSTS.has(host)) scope = normalizeCompany(companyName);
  return { key: `${componentName}|${host}|${scope}`, host };
}
