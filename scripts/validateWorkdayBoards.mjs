// Finds the working host (wdN) and job-site name for Workday tenants and writes
// them to server/cache/ats-discovery/workday.txt as `tenant|wdN|site|name`.
//
// Workday's CXS API makes this cheap to probe:
//   422 -> tenant isn't hosted on this wdN
//   404 -> right host, wrong site name
//   200 -> valid board
//
// Candidates come from the defaults in WorkdayAPI.ts, the existing workday.txt,
// and workday-candidates.txt (tenant, tenant|site, tenant|wdN|site, or a
// myworkdayjobs.com URL per line; `npm run extract-ats-slugs` appends to it).
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

const repoRoot = resolve(dirname(new URL(import.meta.url).pathname), '..');
const discoveryDir = resolve(repoRoot, 'server/cache/ats-discovery');
const outputPath = resolve(discoveryDir, 'workday.txt');
const candidatesPath = resolve(discoveryDir, 'workday-candidates.txt');
const workdayApiPath = resolve(repoRoot, 'server/src/scraping/ats/WorkdayAPI.ts');

const concurrency = Math.max(1, Number(process.env.WORKDAY_VALIDATE_CONCURRENCY || 4));
const HOSTS = ['wd1', 'wd3', 'wd5', 'wd12', 'wd10', 'wd2', 'wd4', 'wd6', 'wd101', 'wd103', 'wd105', 'wd108', 'wd501', 'wd503'];
const COMMON_SITES = [
  'External', 'external', 'Careers', 'careers', 'External_Careers', 'ExternalCareers', 'External_Career_Site',
  'ExternalCareerSite', 'Jobs', 'jobs', 'Search', 'Global', 'GlobalCareers', 'External_Site', 'ExternalSite',
  'Experienced', 'external_experienced', 'Staff', 'en-US',
];
const BODY = JSON.stringify({ limit: 1, offset: 0, searchText: '', appliedFacets: {} });

function titleCase(value) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function siteCandidates(tenant, preferredSite) {
  const upper = titleCase(tenant);
  return Array.from(new Set([
    preferredSite,
    ...COMMON_SITES,
    tenant, upper, `${upper}_Careers`, `${upper}Careers`, `${upper}_External`, `${upper}_External_Careers`,
    `${tenant}_careers`, `${tenant}careers`, `${upper}_External_Site`,
  ].filter(Boolean)));
}

async function probe(tenant, wdN, site) {
  try {
    const response = await fetch(`https://${tenant}.${wdN}.myworkdayjobs.com/wday/cxs/${tenant}/${site}/jobs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: BODY,
      signal: AbortSignal.timeout(15_000),
    });
    if (response.status !== 200) return { status: response.status, total: 0 };
    const payload = await response.json().catch(() => ({}));
    return { status: 200, total: Number(payload.total ?? 0) };
  } catch {
    return { status: 0, total: 0 };
  }
}

function parseCandidateLine(line) {
  const text = line.trim();
  if (!text || text.startsWith('#')) return null;
  const urlMatch = text.match(/([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com\/(?:wday\/cxs\/[a-z0-9-]+\/)?(?:[a-z]{2}-[A-Z]{2}\/)?([A-Za-z0-9_-]+)/i);
  if (urlMatch) return { tenant: urlMatch[1].toLowerCase(), wdN: urlMatch[2].toLowerCase(), site: urlMatch[3] };
  const parts = text.split('|').map((part) => part.trim());
  if (parts.length >= 3 && /^wd\d+$/i.test(parts[1])) {
    return { tenant: parts[0].toLowerCase(), wdN: parts[1].toLowerCase(), site: parts[2], name: parts[3] || undefined };
  }
  return { tenant: parts[0].toLowerCase(), site: parts[1] || undefined };
}

async function readLines(filePath) {
  if (!existsSync(filePath)) return [];
  return (await readFile(filePath, 'utf8')).split(/\r?\n/);
}

async function loadCandidates() {
  const source = await readFile(workdayApiPath, 'utf8');
  const defaults = [...source.matchAll(/\{\s*tenant:\s*'([^']+)',\s*site:\s*'([^']+)'(?:,\s*wdN:\s*'([^']+)')?(?:,\s*name:\s*'([^']+)')?\s*\}/g)]
    .map(([, tenant, site, wdN, name]) => ({ tenant, site, wdN, name }));
  const fromFiles = [...await readLines(outputPath), ...await readLines(candidatesPath)]
    .map(parseCandidateLine)
    .filter(Boolean);

  const byTenant = new Map();
  for (const candidate of [...fromFiles, ...defaults]) {
    const existing = byTenant.get(candidate.tenant) ?? { tenant: candidate.tenant, hints: [] };
    existing.name ??= candidate.name;
    existing.hints.push(candidate);
    byTenant.set(candidate.tenant, existing);
  }
  return Array.from(byTenant.values());
}

async function validateTenant({ tenant, name, hints }) {
  // Exact hints (host + site) first; they come from real job URLs.
  for (const hint of hints) {
    if (hint.wdN && hint.site && (await probe(tenant, hint.wdN, hint.site)).status === 200) {
      return { tenant, wdN: hint.wdN, site: hint.site, name };
    }
  }

  const preferredSite = hints.find((hint) => hint.site)?.site;
  const hostOrder = Array.from(new Set([...hints.map((hint) => hint.wdN).filter(Boolean), ...HOSTS]));
  let host = null;
  for (const wdN of hostOrder) {
    const { status } = await probe(tenant, wdN, preferredSite || 'External');
    if (status === 200) return { tenant, wdN, site: preferredSite || 'External', name };
    if (status === 404) {
      host = wdN;
      break;
    }
  }
  if (!host) return null;

  for (const site of siteCandidates(tenant, preferredSite)) {
    if ((await probe(tenant, host, site)).status === 200) {
      return { tenant, wdN: host, site, name };
    }
  }
  return null;
}

const candidates = await loadCandidates();
console.log(`[WorkdayValidate] Probing ${candidates.length} tenant(s) with concurrency ${concurrency}...`);

const valid = [];
let nextIndex = 0;
let done = 0;
await Promise.all(Array.from({ length: concurrency }, async () => {
  while (nextIndex < candidates.length) {
    const candidate = candidates[nextIndex++];
    const result = await validateTenant(candidate);
    done += 1;
    if (result) valid.push(result);
    if (done % 25 === 0 || done === candidates.length) {
      console.log(`[WorkdayValidate] ${done}/${candidates.length} checked, ${valid.length} valid`);
    }
  }
}));

valid.sort((a, b) => a.tenant.localeCompare(b.tenant));
await mkdir(discoveryDir, { recursive: true });
await writeFile(
  outputPath,
  `${valid.map(({ tenant, wdN, site, name }) => [tenant, wdN, site, name ?? ''].join('|')).join('\n')}\n`,
  'utf8',
);
console.log(`[WorkdayValidate] Wrote ${valid.length} validated board(s) to ${outputPath}`);
