import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { scraperFetch } from '../httpCache/ScraperHttpCache.js';

// Downloads the terms documents in SourceTerms.ts and keeps a snapshot of each: its readable text
// (scripts, navigation, headers and footers dropped, whitespace normalised) in server/terms/<id>.txt,
// with the text's SHA-256 in server/terms/manifest.json. A document whose text no longer matches its
// snapshot has changed, and needs reading again before we rely on it.

export type TermsExtract =
  /** An HTML page: its <main> or <article>, else <body>. */
  | 'html'
  /** An ASP.NET page, whose whole body sits in one <form>: read like 'html', keeping the form's text. */
  | 'aspnet-html'
  /** Plain text or Markdown, as served. */
  | 'text'
  /** Remote OK's API: the legal notice it puts first in the JSON. */
  | 'remoteok-api'
  /** An OpenAPI spec: its info block (title, description, licence, terms of service). */
  | 'openapi-info'
  /** A data.gov.tw dataset record: its title, description, licence and cost (not dates or contacts). */
  | 'datagovtw-dataset';

export interface TermsSnapshotEntry {
  url: string;
  sha256: string;
  chars: number;
  fetchedAt: string;
}

const SERVER_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..');
export const TERMS_DIR = path.join(SERVER_DIR, 'terms');
const MANIFEST_FILE = path.join(TERMS_DIR, 'manifest.json');
const MAX_REDIRECTS = 6;

const NAMED_ENTITIES: Record<string, string> = {
  amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', ndash: '–', mdash: '—', lsquo: '‘', rsquo: '’', ldquo: '“',
  rdquo: '”', hellip: '…', copy: '©', reg: '®', trade: '™', sect: '§', middot: '·', bull: '•', laquo: '«', raquo: '»',
  szlig: 'ß', euro: '€', deg: '°', ordm: 'º', ordf: 'ª', iexcl: '¡', iquest: '¿',
};
// Latin letters with accents: &eacute; &Uuml; &ccedil; ...
const ACCENTS: Record<string, string> = { grave: '\u0300', acute: '\u0301', circ: '\u0302', tilde: '\u0303', uml: '\u0308', ring: '\u030a', cedil: '\u0327' };
const LIGATURES: Record<string, string> = { aelig: 'æ', AElig: 'Æ', oslash: 'ø', Oslash: 'Ø', oelig: 'œ', OElig: 'Œ' };

function namedEntity(name: string): string | undefined {
  if (LIGATURES[name]) return LIGATURES[name];
  const accent = name.match(/^([a-zA-Z])(grave|acute|circ|tilde|uml|ring|cedil)$/);
  if (accent) return `${accent[1]}${ACCENTS[accent[2]]}`.normalize('NFC');
  return NAMED_ENTITIES[name.toLowerCase()];
}

function decodeEntities(text: string): string {
  // Twice: some pages encode their entities again (&amp;eacute;).
  let decoded = text;
  for (let pass = 0; pass < 2; pass += 1) {
    decoded = decoded.replace(/&(#x[\da-f]+|#\d+|[a-z]+);/gi, (entity, code: string) => {
      if (code.startsWith('#x') || code.startsWith('#X')) return String.fromCodePoint(Number.parseInt(code.slice(2), 16));
      if (code.startsWith('#')) return String.fromCodePoint(Number.parseInt(code.slice(1), 10));
      return namedEntity(code) ?? entity;
    });
  }
  return decoded;
}

/** An HTML page's readable text, one block per line. Forms are dropped unless `keepForms`. */
const MIN_MAIN_TEXT = 500;

function visibleTextLength(html: string): number {
  return html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().length;
}

export function htmlToTermsText(html: string, keepForms = false): string {
  let body = html
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(keepForms
      ? /<(script|style|noscript|svg|template|head|iframe|button|select|textarea)\b[\s\S]*?<\/\1>/gi
      : /<(script|style|noscript|svg|template|head|iframe|form|button|select)\b[\s\S]*?<\/\1>/gi, ' ');
  // A <main> or <article> holding next to no text isn't where the terms are: 7-Eleven's terms page has an empty <main>
  // beside 100k characters of terms, and its reading came out empty (2026-10-10). The whole body is read then.
  const main = [body.match(/<main\b[\s\S]*<\/main>/i)?.[0], body.match(/<article\b[\s\S]*<\/article>/i)?.[0]]
    .find((part) => part !== undefined && visibleTextLength(part) >= MIN_MAIN_TEXT);
  if (main) {
    body = main;
  } else {
    body = body.match(/<body\b[\s\S]*<\/body>/i)?.[0] ?? body;
    body = body.replace(/<(nav|header|footer|aside)\b[\s\S]*?<\/\1>/gi, ' ');
  }
  const text = body
    .replace(/<(br|\/p|\/div|\/li|\/h[1-6]|\/tr|\/section|\/dd|\/dt|\/blockquote|\/pre)\b[^>]*>/gi, '\n')
    .replace(/<li\b[^>]*>/gi, '\n• ')
    .replace(/<[^>]+>/g, ' ');
  return normalizeTermsText(decodeEntities(text));
}

/** Whitespace normalised per line, blank lines dropped: the form snapshots are compared in. */
export function normalizeTermsText(text: string): string {
  return text
    .replace(/\r/g, '')
    .split('\n')
    .map((line) => line.replace(/[\s ​]+/g, ' ').trim())
    .filter(Boolean)
    .join('\n');
}

export function extractTermsText(body: string, extract: TermsExtract): string {
  if (extract === 'text') return normalizeTermsText(body);
  if (extract === 'datagovtw-dataset') {
    const record = ((JSON.parse(body) as { result?: Record<string, unknown> }).result ?? {}) as Record<string, unknown>;
    return normalizeTermsText(JSON.stringify({ title: record.title, description: record.description, license: record.license, cost: record.cost, notes: record.notes }, null, 2));
  }
  if (extract === 'openapi-info') {
    const info = (JSON.parse(body) as { info?: Record<string, unknown> }).info ?? {};
    return normalizeTermsText(JSON.stringify({ title: info.title, description: info.description, license: info.license, termsOfService: info.termsOfService }, null, 2));
  }
  if (extract === 'remoteok-api') {
    const first = (JSON.parse(body) as Array<Record<string, unknown>>)[0] ?? {};
    return normalizeTermsText(String(first.legal ?? JSON.stringify(first)));
  }
  return htmlToTermsText(body, extract === 'aspnet-html');
}

export function termsSha256(text: string): string {
  return createHash('sha256').update(text).digest('hex');
}

/**
 * The Internet Archive's latest good capture of a URL. Its lookup API answers inconsistently (some
 * captures match only with the scheme, some only without, and some requests come back empty), so ask
 * both ways, a few times.
 */
async function latestArchivedCopy(url: string): Promise<{ timestamp: string } | null> {
  const forms = [url.replace(/^https?:\/\//, ''), url];
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    for (const form of forms) {
      const lookup = await scraperFetch(`https://archive.org/wayback/available?url=${encodeURIComponent(form)}`, {
        headers: { Accept: 'application/json' },
        signal: AbortSignal.timeout(30_000),
      }, { noStore: true });
      const closest = ((await lookup.json()) as { archived_snapshots?: { closest?: { timestamp?: string; status?: string } } }).archived_snapshots?.closest;
      if (closest?.timestamp && closest.status === '200') return { timestamp: closest.timestamp };
    }
    await new Promise((resolve) => setTimeout(resolve, 3_000 * attempt));
  }
  return null;
}

const MAX_DOCUMENT_BYTES = 5 * 1024 * 1024;
// The request's time limit doesn't always reach a body that stalls part way in the busy server (2026-10-10: the terms
// re-read sat on one 600-character page for over 20 minutes; it read in 1.5 s from a fresh process), so the body has a
// deadline of its own.
const BODY_READ_LIMIT_MS = 60_000;

/** A document's body, at most MAX_DOCUMENT_BYTES (a link that leads to a huge or endless page stops there), within BODY_READ_LIMIT_MS. */
async function readBody(response: Response): Promise<string> {
  const reader = response.body?.getReader();
  if (!reader) return '';
  const decoder = new TextDecoder();
  let text = '';
  let bytes = 0;
  let timer: NodeJS.Timeout | undefined;
  const deadline = new Promise<'deadline'>((resolve) => { timer = setTimeout(() => resolve('deadline'), BODY_READ_LIMIT_MS); });
  try {
    while (bytes < MAX_DOCUMENT_BYTES) {
      const next = await Promise.race([reader.read(), deadline]);
      if (next === 'deadline') throw new DOMException(`The body did not arrive within ${BODY_READ_LIMIT_MS / 1000} s (aborted due to timeout)`, 'TimeoutError');
      if (next.done) break;
      bytes += next.value.byteLength;
      text += decoder.decode(next.value, { stream: true });
    }
  } finally {
    clearTimeout(timer);
    void reader.cancel().catch(() => undefined);
  }
  return text + decoder.decode();
}

/**
 * Fetches a document through scraperFetch (our crawler's identity, robots.txt), following redirects
 * one hop at a time. `viaArchive` reads the Internet Archive's latest capture instead, for sites that
 * turn our crawler away (a bot wall, or robots.txt); archivedAt says when that capture was taken.
 */
export async function fetchTermsDocument(
  url: string,
  extract: TermsExtract,
  viaArchive = false,
  fetchOptions: { quiet?: boolean } = {},
): Promise<{ finalUrl: string; text: string; archivedAt?: string }> {
  if (viaArchive) {
    const closest = await latestArchivedCopy(url);
    if (!closest) throw new Error(`no archived copy of ${url}`);
    // "id_" asks for the page exactly as captured, without the archive's toolbar.
    const archived = await fetchTermsDocument(`https://web.archive.org/web/${closest.timestamp}id_/${url}`, extract, false, fetchOptions);
    return { finalUrl: url, text: archived.text, archivedAt: closest.timestamp };
  }
  let current = url;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop += 1) {
    const response = await scraperFetch(current, {
      redirect: 'manual',
      headers: { Accept: extract === 'html' || extract === 'aspnet-html' || extract === 'text' ? 'text/html,text/plain;q=0.9,*/*;q=0.5' : 'application/json' },
      signal: AbortSignal.timeout(30_000),
    }, { noStore: true, quiet: fetchOptions.quiet });
    const location = response.headers.get('location');
    if (response.status >= 300 && response.status < 400 && location) {
      await response.body?.cancel().catch(() => undefined);
      current = new URL(location, current).href;
      continue;
    }
    if (!response.ok) {
      await response.body?.cancel().catch(() => undefined);
      throw new Error(`${response.status} ${response.statusText} for ${current}`);
    }
    return { finalUrl: current, text: extractTermsText(await readBody(response), extract) };
  }
  throw new Error(`too many redirects from ${url}`);
}

export function snapshotFile(id: string): string {
  return path.join(TERMS_DIR, `${id}.txt`);
}

export function readManifest(): Record<string, TermsSnapshotEntry> {
  return existsSync(MANIFEST_FILE) ? JSON.parse(readFileSync(MANIFEST_FILE, 'utf8')) as Record<string, TermsSnapshotEntry> : {};
}

export function readSnapshot(id: string): string | null {
  return existsSync(snapshotFile(id)) ? readFileSync(snapshotFile(id), 'utf8') : null;
}

export function writeSnapshot(id: string, url: string, text: string, manifest: Record<string, TermsSnapshotEntry>): void {
  mkdirSync(TERMS_DIR, { recursive: true });
  writeFileSync(snapshotFile(id), `${text}\n`);
  manifest[id] = { url, sha256: termsSha256(`${text}\n`), chars: text.length, fetchedAt: new Date().toISOString() };
  const sorted = Object.fromEntries(Object.entries(manifest).sort(([a], [b]) => a.localeCompare(b)));
  writeFileSync(MANIFEST_FILE, `${JSON.stringify(sorted, null, 2)}\n`);
}

/** Lines in one text but not the other, for a quick look at what changed. */
export function changedLines(before: string, after: string, limit = 12): { removed: string[]; added: string[] } {
  const beforeLines = new Set(before.split('\n'));
  const afterLines = new Set(after.split('\n'));
  return {
    removed: [...beforeLines].filter((line) => !afterLines.has(line)).slice(0, limit),
    added: [...afterLines].filter((line) => !beforeLines.has(line)).slice(0, limit),
  };
}
