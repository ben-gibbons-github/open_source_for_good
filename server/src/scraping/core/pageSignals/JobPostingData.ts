// The JobPosting structured data a job page offers search engines (https://schema.org/JobPosting,
// https://developers.google.com/search/docs/appearance/structured-data/job-posting): who is hiring,
// their website when given, and the posting's description. PageSignalsCheck.ts keeps what it says about
// the employer (EmployerContextStore.ts).

export interface JobPostingData {
  /** hiringOrganization.name: the employer's name as it gives it. */
  organizationName: string;
  /** hiringOrganization.sameAs or .url, when given. */
  organizationUrls: string[];
  /** The posting's description (HTML as served). */
  description: string;
}

type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };

function isJobPosting(node: { [key: string]: JsonValue }): boolean {
  const type = node['@type'];
  const types = Array.isArray(type) ? type : [type];
  return types.some((value) => typeof value === 'string' && /(?:^|\/)JobPosting$/.test(value));
}

function findJobPosting(value: JsonValue, depth = 0): { [key: string]: JsonValue } | null {
  if (!value || typeof value !== 'object' || depth > 4) return null;
  if (Array.isArray(value)) {
    for (const item of value) {
      const found = findJobPosting(item, depth + 1);
      if (found) return found;
    }
    return null;
  }
  if (isJobPosting(value)) return value;
  return findJobPosting(value['@graph'] ?? null, depth + 1);
}

function text(value: JsonValue | undefined): string {
  return typeof value === 'string' ? value.trim() : '';
}

function urls(value: JsonValue | undefined): string[] {
  const values = Array.isArray(value) ? value : [value];
  return values.map((item) => text(item as JsonValue)).filter((item) => /^https?:\/\//i.test(item));
}

/** The first JobPosting node in the page's JSON-LD, whole (EmployerSitesAPI.ts maps it to a job). */
export function readJobPostingNode(html: string): Record<string, unknown> | null {
  for (const [, body] of html.matchAll(/<script\b[^>]*type\s*=\s*["']?application\/ld\+json["']?[^>]*>([\s\S]*?)<\/script\s*>/gi)) {
    try {
      const posting = findJobPosting(JSON.parse(body.trim()) as JsonValue);
      if (posting) return posting;
    } catch {
      // Not valid JSON: try the next block.
    }
  }
  return null;
}

/** The first JobPosting in the page's JSON-LD, or null (no markup, or markup that isn't valid JSON). */
export function readJobPostingData(html: string): JobPostingData | null {
  for (const [, body] of html.matchAll(/<script\b[^>]*type\s*=\s*["']?application\/ld\+json["']?[^>]*>([\s\S]*?)<\/script\s*>/gi)) {
    let parsed: JsonValue;
    try {
      parsed = JSON.parse(body.trim()) as JsonValue;
    } catch {
      continue;
    }
    const posting = findJobPosting(parsed);
    if (!posting) continue;
    const organization = posting.hiringOrganization;
    const org = organization && typeof organization === 'object' && !Array.isArray(organization) ? organization : {};
    return {
      organizationName: typeof organization === 'string' ? organization.trim() : text(org.name),
      organizationUrls: [...urls(org.sameAs), ...urls(org.url)],
      description: text(posting.description),
    };
  }
  return null;
}

// Tag patterns stop at the next '<' ([^<>]*, not [^>]*): with [^>]*, every '<' in a long run without '>' (a minified
// script's comparisons) was read on to the far '>', so a 1 MB page took 33 s, and the page checks held the server's one
// thread for up to two minutes at a time (2026-10-06).
/** The inner HTML of the element an opening tag starts, matched to its own closing tag (nested ones of its kind counted). */
function elementInner(html: string, openStart: number, openEnd: number, tagName: string): string {
  const tags = new RegExp(`<(/?)${tagName}\\b[^<>]*>`, 'gi');
  tags.lastIndex = openEnd;
  let depth = 1;
  for (let match = tags.exec(html); match; match = tags.exec(html)) {
    if (match[0].endsWith('/>')) continue;
    depth += match[1] ? -1 : 1;
    if (depth === 0) return html.slice(openEnd, match.index);
  }
  return '';
}

/** An itemprop's value inside the page: a meta tag's content, else the element's inner HTML. */
function itemprop(html: string, name: string): string {
  const tags = /<([a-z][a-z0-9]*)\b[^<>]*>/gi;
  const wanted = new RegExp(`\\bitemprop\\s*=\\s*["']${name}["']`, 'i');
  let open: RegExpExecArray | null = null;
  for (let match = tags.exec(html); match; match = tags.exec(html)) {
    if (wanted.test(match[0])) {
      open = match;
      break;
    }
  }
  if (!open) return '';
  const content = open[0].match(/\bcontent\s*=\s*"([^"]*)"/i)?.[1];
  if (content !== undefined) return content.trim();
  return elementInner(html, open.index, open.index + open[0].length, open[1]).trim();
}

/**
 * The JobPosting a page gives as schema.org microdata (itemscope itemtype=".../JobPosting", itemprop="title" and
 * "description"), for pages without JSON-LD: SAP SuccessFactors career sites mark their postings this way (2026-10-06,
 * about 39,000 stored jobs with no description from their list).
 */
export function readJobPostingMicrodata(html: string): { title: string; description: string } | null {
  const scope = /\bitemtype\s*=\s*["']https?:\/\/schema\.org\/JobPosting["']/i.exec(html);
  if (!scope) return null;
  const rest = html.slice(scope.index);
  const description = itemprop(rest, 'description');
  if (!description) return null;
  return { title: itemprop(rest, 'title').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim(), description };
}
