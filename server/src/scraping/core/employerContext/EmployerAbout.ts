import { sanitizeJobDescription } from '../ScrapeDescriptionUtils.js';

// What a job ad says about its employer, for the employer AI prompt (SearchCompanyAiUnified.ts): a short
// excerpt of the ad's "About us" part, and the employer's own website. Several companies can share a
// name ("Patch", "Neon", "Relay"), and the name alone sent the AI to the wrong one; the employer's own
// words and domain tell them apart.

/** The longest excerpt kept: enough to identify the employer, not a copy of the ad. */
export const ABOUT_EXCERPT_CHARS = 320;

const LEGAL_OR_GENERIC_WORDS = new Set([
  'inc', 'incorporated', 'llc', 'ltd', 'limited', 'plc', 'corp', 'corporation', 'co', 'company',
  'gmbh', 'mbh', 'ag', 'se', 'kg', 'sa', 'sas', 'sarl', 'srl', 'spa', 'bv', 'nv', 'oy', 'ab',
  'pty', 'pte', 'lp', 'llp', 'pc', 'careers', 'jobs', 'hiring',
]);

function squash(value: string): string {
  return value.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]/g, '');
}

function nameWords(name: string): string[] {
  // "RISE (rise.ph)": a qualifier we add to tell same-named employers apart isn't part of the name.
  const words = name.replace(/\s*\([^)]*\)/g, ' ').normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/&/g, ' and ').split(/[^A-Za-z0-9]+/).filter(Boolean);
  if (words.length > 1 && words[0].toLowerCase() === 'the') words.shift();
  while (words.length > 1 && LEGAL_OR_GENERIC_WORDS.has(words[words.length - 1].toLowerCase())) words.pop();
  return words;
}

/** The company name squashed to letters and digits, without "The" or a trailing legal form ('' when too short to trust). */
export function squashedEmployerName(name: string): string {
  const squashed = squash(nameWords(name).join(''));
  return squashed.length >= 3 ? squashed : '';
}

/** Ad text as lines: block-level tags and bullets start new lines, the rest is plain text. */
function adLines(text: string): string[] {
  return String(text ?? '')
    .replace(/<(?:br|\/p|\/div|\/li|\/h[1-6]|\/ul|\/ol|\/section|\/tr)\b[^>]*>/gi, '\n')
    .replace(/<(?:li|h[1-6]|p|div|section)\b[^>]*>/gi, '\n')
    .split(/\n|\s[•*]\s/)
    .map((line) => sanitizeJobDescription(line))
    .filter(Boolean);
}

// Headings that introduce the employer, in the languages the jobs come in. "About the role", "About
// you" and the like introduce the job, so they aren't here.
const ABOUT_HEADING = new RegExp(
  '^(?:about (?:us|the company|the organi[sz]ation|the employer|our company|our organi[sz]ation|the business)'
  + '|who we are|who are we|our (?:mission|story|company)|company (?:overview|description|profile|information)|the company'
  + '|über uns|wer wir sind|unternehmensprofil|à propos(?: de nous)?|a propos(?: de nous)?|qui sommes-nous'
  + '|sobre (?:nós|nos|nosotros|a empresa|la empresa)|quiénes somos|over ons|wie zijn wij|om oss|om os|chi siamo)'
  + '\\b\\s*[:!.\\-–—]?\\s*',
  'i',
);

function isAboutEmployerHeading(line: string, squashedName: string): { rest: string } | null {
  const heading = line.match(ABOUT_HEADING);
  if (heading) return { rest: line.slice(heading[0].length) };
  if (!squashedName || !/^about\s/i.test(line)) return null;
  // "About Zero Homes", "About Zero Homes: ...", or run into the paragraph ("About The Engine The Engine
  // supports ..."): the employer's name after "About" (with or without its "The"), then the text.
  let words = line.split(/\s+/).slice(1);
  if (words[0]?.toLowerCase() === 'the') words = words.slice(1);
  for (let count = 1; count <= Math.min(6, words.length); count += 1) {
    if (squash(words.slice(0, count).join('')) === squashedName) {
      return { rest: words.slice(count).join(' ').replace(/^[:!.\-–—\s]+/, '') };
    }
  }
  return null;
}

/** Sentences of a text, split after . ! ? (not after abbreviations like "Inc." or "e.g."). */
function sentences(text: string): string[] {
  return text.split(/(?<=[.!?])(?<!\b(?:inc|ltd|co|corp|llc|e\.g|i\.e|etc|st|no|vs|mr|ms|dr|u\.s)\.)\s+(?=[A-Z0-9"“(])/i).filter(Boolean);
}

/** Whole sentences up to the excerpt length (or the first sentence cut at a word, with an ellipsis). */
function clip(text: string): string {
  const cleaned = text.replace(/\s+/g, ' ').replace(/^[\s:–—-]+/, '').trim();
  if (cleaned.length <= ABOUT_EXCERPT_CHARS) return cleaned;
  let kept = '';
  for (const sentence of sentences(cleaned)) {
    if ((kept ? kept.length + 1 : 0) + sentence.length > ABOUT_EXCERPT_CHARS) break;
    kept = kept ? `${kept} ${sentence}` : sentence;
  }
  if (kept) return kept;
  const cut = cleaned.slice(0, ABOUT_EXCERPT_CHARS - 1);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(' '), 40)).trim()}…`;
}

function mentionsName(sentence: string, squashedName: string): boolean {
  if (!squashedName) return false;
  const words = sentence.split(/\s+/);
  for (let start = 0; start < Math.min(words.length, 8); start += 1) {
    let joined = '';
    for (let end = start; end < Math.min(words.length, start + 6); end += 1) {
      joined += squash(words[end]);
      if (joined === squashedName) return true;
      if (!squashedName.startsWith(joined)) break;
    }
  }
  return false;
}

// "Zero Homes is ...", "At Zero Homes, we ...", "Founded in 2015, Zero Homes builds ...".
const DESCRIBES_ITSELF = /\b(?:is|are|was|were|has been|helps|builds|provides|offers|delivers|serves|creates|develops|makes|operates|exists|works|supports|specializes|specialises|was founded|founded|we|we're|our)\b/i;
const ABOUT_US = /\b(?:we|we're|our|us)\b/i;
// "Acme is seeking an engineer", "Acme is hiring ...", "Acme is an equal opportunity employer": about the job, not the employer.
const ABOUT_THE_JOB = /\b(?:is|are) (?:seeking|hiring|looking for|recruiting|searching for)\b|\bseeks\b|\bhas an? (?:opening|opportunity|vacancy)\b|\binvites applications\b|\bwe(?:'re| are) (?:seeking|hiring|looking for)\b|\bjoin (?:our|the) team\b|\b(?:is|are) growing\b|\blooking for (?:talented|passionate|great|motivated|experienced)\b|\bgrowing (?:our|the) team\b|\bequal (?:employment )?opportunity\b|\bE-Verify\b|\bdoes not discriminate\b|\bdrug[- ]free workplace\b/i;

/**
 * A short excerpt of what the ad says about its employer: the paragraph under an "About us" (or
 * "About <employer>") heading, else the first sentences that name the employer and say what it is.
 * '' when the ad says nothing about it.
 */
export function aboutEmployerExcerpt(adText: string, companyName: string): string {
  const squashedName = squashedEmployerName(companyName);
  const lines = adLines(adText);
  for (let index = 0; index < lines.length; index += 1) {
    const heading = isAboutEmployerHeading(lines[index], squashedName);
    if (!heading) continue;
    // The heading's own line may carry the paragraph; otherwise it's the next line(s).
    let body = heading.rest;
    for (let next = index + 1; body.length < ABOUT_EXCERPT_CHARS && next < lines.length && next <= index + 3; next += 1) {
      if (isAboutEmployerHeading(lines[next], squashedName) || /^about (?:the )?(?:role|job|position|you|opportunity)\b/i.test(lines[next])) break;
      body = body ? `${body} ${lines[next]}` : lines[next];
    }
    if (body.length >= 40) return clip(body);
  }
  const text = lines.join(' ');
  const all = sentences(text);
  const first = all.findIndex((sentence) => mentionsName(sentence, squashedName) && DESCRIBES_ITSELF.test(sentence) && !ABOUT_THE_JOB.test(sentence));
  if (first < 0) return '';
  // Then the sentences that go on about the employer ("We ...", "Our ..."), not the job's.
  const kept = [all[first]];
  for (const sentence of all.slice(first + 1, first + 3)) {
    if ((!mentionsName(sentence, squashedName) && !ABOUT_US.test(sentence)) || ABOUT_THE_JOB.test(sentence)) break;
    kept.push(sentence);
  }
  return clip(kept.join(' '));
}

// Two-part public suffixes, so "acme.co.uk" names "acme" and not "co".
const TWO_PART_SUFFIXES = new Set([
  'co.uk', 'org.uk', 'ac.uk', 'gov.uk', 'me.uk', 'com.au', 'org.au', 'net.au', 'edu.au', 'gov.au', 'co.nz', 'org.nz',
  'com.br', 'org.br', 'com.mx', 'co.jp', 'co.in', 'org.in', 'co.za', 'org.za', 'com.sg', 'com.hk', 'co.kr', 'com.tr',
  'com.ar', 'com.co', 'com.ph', 'com.my', 'co.il', 'com.cn', 'com.tw', 'co.id',
]);

// Hosts that aren't an employer's own site even when a name matches them: job platforms, social media.
const NOT_EMPLOYER_SITES = /(?:^|\.)(?:lever\.co|greenhouse\.io|ashbyhq\.com|myworkdayjobs\.com|myworkdaysite\.com|workable\.com|linkedin\.com|facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|tiktok\.com|glassdoor\.[a-z.]+|indeed\.[a-z.]+|breezy\.hr|recruitee\.com|personio\.(?:de|com)|teamtailor\.com|bamboohr\.com|applicantpro\.com|icims\.com|paylocity\.com|adp\.com|jobvite\.com|smartrecruiters\.com|oraclecloud\.com|successfactors\.(?:com|eu)|taleo\.net|ultipro\.com|dayforcehcm\.com|pinpointhq\.com|rippling\.com|applytojob\.com|wellfound\.com|builtin\.com|crunchbase\.com|google\.com|goo\.gl|bit\.ly|eightfold\.ai|cornerstoneondemand\.com|csod\.com|jazzhr\.com|workforcenow\.adp\.com)$/i;

/** The registrable domain of a host ("careers.acme.co.uk" -> "acme.co.uk"), or '' for an IP or bare name. */
export function registrableDomain(host: string): string {
  const parts = host.toLowerCase().replace(/\.$/, '').split('.').filter(Boolean);
  if (parts.length < 2 || /^\d+$/.test(parts[parts.length - 1])) return '';
  const lastTwo = parts.slice(-2).join('.');
  return TWO_PART_SUFFIXES.has(lastTwo) ? (parts.length >= 3 ? parts.slice(-3).join('.') : '') : lastTwo;
}

const DOMAIN_PREFIXES = ['get', 'join', 'try', 'go', 'hey', 'hello', 'meet', 'use', 'with', 'the', 'we', 'my'];
const DOMAIN_SUFFIXES = ['hq', 'app', 'inc', 'co', 'group', 'global', 'labs', 'health', 'careers', 'jobs', 'ai', 'io', 'tech', 'usa', 'us', 'online', 'official'];

/** Whether a domain's name part is this employer's name ("zerohomes.io", "getplume.co", "acmehq.com"). */
export function domainMatchesEmployer(domain: string, companyName: string): boolean {
  const label = domain.split('.')[0];
  const words = nameWords(companyName);
  const name = squashedEmployerName(companyName);
  if (!label || !name || label.length < 3) return false;
  if (label === name) return true;
  for (const prefix of ['', ...DOMAIN_PREFIXES]) {
    for (const suffix of ['', ...DOMAIN_SUFFIXES]) {
      if ((prefix || suffix) && label === `${prefix}${name}${suffix}`) return true;
    }
  }
  // The name's first words ("arcadia" for "Arcadia Solutions"), five letters or more.
  for (let count = 1; count < words.length; count += 1) {
    const leading = squash(words.slice(0, count).join(''));
    if (leading.length >= 5 && label === leading) return true;
  }
  return false;
}

/** Domains written in a text ("www.acme.io", "https://acme.io/careers", "acme.com"). */
export function domainsInText(text: string): string[] {
  const found = new Set<string>();
  for (const match of String(text ?? '').matchAll(/\b(?:https?:\/\/)?(?:www\.)?((?:[a-z0-9-]+\.)+[a-z]{2,24})\b(?![@\w-])/gi)) {
    const host = match[1].toLowerCase();
    if (/\.(?:png|jpe?g|gif|svg|pdf|docx?|html?|php|aspx?|js|css)$/.test(host)) continue;
    const domain = registrableDomain(host);
    if (domain) found.add(domain);
  }
  return [...found];
}

/**
 * The employer's own website among candidate URLs or hosts (a job page's own address, links in the ad,
 * the structured data's organization URL): the first whose domain is the employer's name. '' when none is.
 */
export function employerWebsite(candidates: readonly string[], companyName: string): string {
  for (const candidate of candidates) {
    const value = String(candidate ?? '').trim();
    if (!value) continue;
    let host = value;
    try {
      host = /^[a-z][a-z0-9+.-]*:\/\//i.test(value) ? new URL(value).hostname : value.split(/[/?#]/)[0];
    } catch {
      continue;
    }
    const domain = registrableDomain(host.replace(/^www\./i, ''));
    if (!domain || NOT_EMPLOYER_SITES.test(domain) || NOT_EMPLOYER_SITES.test(host)) continue;
    if (domainMatchesEmployer(domain, companyName)) return domain;
  }
  return '';
}
