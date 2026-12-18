// DISABLED (SmartRecruiters): do not scrape this source. Why: SmartRecruiters' Candidate Terms of Use
// forbid using "automatic means to access content or data from other users", and its postings API
// admits only LinkedIn's bot (robots.txt), so it controls who takes job postings by machine; reading
// the same postings from career pages would sidestep that
// (https://www.smartrecruiters.com/legal/terms-of-use/). Only re-enable with SmartRecruiters' written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaKey, metaPairs, seniorityPairs } from '../core/JobMetaTags.js';
import { getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached, scrapedJobCount } from '../core/ScrapeRunContext.js';
import { fetchPortalJobsFromEndpointList } from '../core/GenericEndpointPortalAPI.js';
import { fetchHtml } from '../core/PaginatedHtmlScrapeUtils.js';
import { extractDescriptionFromHtml } from '../core/ScrapeDescriptionUtils.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

// SmartRecruiters public jobs API
// GET https://api.smartrecruiters.com/v1/companies/{slug}/postings
// Returns paginated job postings (offset/limit, up to 100 per page).

export const DEFAULT_SR_COMPANIES = [
  // ── Tech ──────────────────────────────────────────────────────────────────
  'bosch', 'siemens', 'continental', 'zeiss', 'bayer', 'basf',
  'henkel', 'covestro', 'lanxess', 'evonik', 'merck-kgaa', 'degussa',
  'sap', 'software-ag', 'gk-software', 'nttdata', 'tata-consulting',
  'infosys-bpm', 'wipro-limited', 'hcl-technologies', 'tech-mahindra',
  'mphasis-ltd', 'hexaware-tech', 'mindtree-ltd', 'cyient', 'zensar',
  'persistent-systems', 'mastech', 'geometric', 'infosonics', 'mascon',
  // ── Retail / Consumer ─────────────────────────────────────────────────────
  'ikea', 'h-and-m', 'zara-inditex', 'mango-fashion', 'uniqlo',
  'topshop', 'primark', 'next-plc', 'marks-spencer', 'john-lewis',
  'debenhams', 'selfridges', 'harrods', 'fortnum-mason', 'harvey-nichols',
  'aldi', 'lidl', 'rewe', 'edeka', 'netto', 'penny-market',
  'carrefour', 'leclerc', 'intermarche', 'auchan', 'casino-group',
  'metro-group', 'real-hypermarkt', 'kaufland', 'globus',
  // ── Finance ───────────────────────────────────────────────────────────────
  'ing-group', 'ing-bank', 'abn-amro', 'rabobank', 'fortis',
  'bnp-paribas', 'credit-agricole', 'societe-generale', 'natixis',
  'credit-mutuel', 'bpce', 'la-banque-postale', 'cic', 'bred',
  'deutsche-bank', 'commerzbank', 'dz-bank', 'hvb-unicredit',
  'helaba', 'lbbw', 'bayernlb', 'norddeutsche', 'hamburger',
  'sparkasse', 'volksbank', 'postbank', 'comdirect',
  'unicredit', 'intesa-sanpaolo', 'mediobanca', 'banca-sella',
  'ubi-banca', 'bper-banca', 'credem', 'cariparma',
  'bbva', 'banco-sabadell', 'caixabank', 'bankinter', 'unicaja',
  'santander-spain', 'ibercaja', 'abanca', 'cajamar',
  'lloyds', 'barclays', 'hsbc', 'natwest', 'standard-chartered',
  'rbs', 'tesco-bank', 'virgin-money', 'metro-bank', 'monzo-bank',
  // ── Healthcare ────────────────────────────────────────────────────────────
  'fresenius', 'fresenius-medical', 'dialysis-fresenius',
  'rhoen-klinikum', 'helios-hospitals', 'asklepios', 'sana-kliniken',
  'ameos', 'damp-gruppe', 'mediclin', 'paracelsus', 'schoen-klinik',
  'spital-group', 'hirslanden', 'luzerner', 'kantonsspital',
  'nhs-england', 'nhs-scotland', 'nhs-wales', 'bupa', 'spire',
  'nuffield-health', 'ramsay-health', 'hca-uk', 'cleveland-clinic-uk',
  // ── Energy ────────────────────────────────────────────────────────────────
  'eon-energy', 'rwe', 'vattenfall', 'uniper', 'innogy',
  'enbw', 'bayernwerk', 'stadtwerke', 'thega', 'enercity',
  'swe', 'mvv-energie', 'ewe', 'sw-kiel', 'hew',
  'total-energies', 'suez-energie', 'engie-france', 'direct-energie',
  'areva', 'edf-france', 'gdf-suez', 'compagnie-nationale',
  'red-electrica', 'iberdrola', 'endesa', 'gas-natural', 'naturgy',
  'enagas', 'repsol', 'cepsa', 'galp',
  // ── Manufacturing ────────────────────────────────────────────────────────
  'volkswagen', 'bmw-group', 'mercedes-benz', 'daimler',
  'porsche', 'audi-ag', 'seat', 'skoda', 'bentley', 'lamborghini',
  'man-truck', 'daf', 'scania', 'volvo-trucks', 'renault-trucks',
  'iveco', 'neoplan', 'evobus', 'solaris',
  'airbus', 'safran', 'thales', 'mbda', 'dassault-aviation',
  'leonardo', 'finmeccanica', 'alenia', 'agustawestland',
  'rheinmetall', 'hensoldt', 'diehl', 'krauss-maffei',
];

const DEFAULT_SR_MAX_COMPANIES = Number(process.env.SR_MAX_COMPANIES) || 5_000
const DEFAULT_SR_MAX_DETAIL_FETCHES = 50
const DEFAULT_SR_CONCURRENCY = 6
const SR_PAGE_SIZE = 100
// The postings API pages deep (Domino's lists ~25k); the old 50-page stop kept 5,000 per company.
const SR_MAX_PAGES = 300

interface SrJob {
  id?: string
  name?: string
  company?: { identifier?: string; name?: string }
  location?: {
    country?: string
    city?: string
    region?: string
    remote?: boolean
    hybrid?: boolean
    fullLocation?: string
    latitude?: string
    longitude?: string
  }
  typeOfEmployment?: { label?: string } | string
  department?: { label?: string }
  function?: { label?: string }
  industry?: { label?: string }
  experienceLevel?: { id?: string; label?: string }
  customField?: Array<{ fieldLabel?: string; valueLabel?: string }>
  language?: { label?: string }
  releasedDate?: string
  ref?: string
}

interface SrResponse {
  content?: SrJob[]
  totalFound?: number
}

async function hydrateSmartRecruiterDescription(company: string, job: SrJob, publicUrl: string): Promise<string> {
  const id = String(job.id ?? '').trim();
  if (!id) {
    return '';
  }

  const detailUrl = `https://api.smartrecruiters.com/v1/companies/${encodeURIComponent(company)}/postings/${encodeURIComponent(id)}`;
  const payload = await fetchJson(detailUrl) as { jobAd?: { sections?: Record<string, { text?: string } | string> }; content?: string; description?: string };
  const sections = payload?.jobAd?.sections ?? {};
  const sectionText = ['companyDescription', 'jobDescription', 'qualifications', 'additionalInformation']
    .map((key) => {
      const section = sections[key];
      return typeof section === 'string' ? section : String(section?.text ?? '');
    })
    .filter((text) => text.trim().length > 0)
    .join('\n\n');
  const directDescription = sectionText
    || (typeof payload?.content === 'string' ? payload.content : '')
    || (typeof payload?.description === 'string' ? payload.description : '');

  if (directDescription && directDescription.trim().length > 40) {
    return directDescription.trim();
  }

  const html = await fetchHtml(publicUrl);
  if (!html) {
    return '';
  }

  return extractDescriptionFromHtml(html, String(job.name ?? ''), 2000);
}

function toCoordinate(value: string | undefined): number | undefined {
  const parsed = Number(value);
  return value !== undefined && value !== '' && Number.isFinite(parsed) ? parsed : undefined;
}

function mapSrJob(companySlug: string, job: SrJob): NormalizedPortalJob | null {
  const title = String(job.name ?? '').trim()
  const id = String(job.id ?? '').trim()
  if (!title || !id) return null
  const identifier = String(job.company?.identifier ?? companySlug).trim() || companySlug
  const location = job.location?.fullLocation
    || [job.location?.city, job.location?.region, job.location?.country].filter(Boolean).join(', ')
    || (job.location?.remote ? 'Remote' : 'Unknown')
  const type = typeof job.typeOfEmployment === 'string'
    ? job.typeOfEmployment
    : String(job.typeOfEmployment?.label ?? 'Full-time')
  return {
    title,
    company: String(job.company?.name ?? '').trim() || prettifyCompanySlug(companySlug),
    location,
    remote: job.location?.remote || job.location?.hybrid ? 'Remote' : 'Unknown',
    type: type.replace(/_/g, ' '),
    // `ref` is the API URL; send people to the public posting instead.
    sourceUrl: `https://jobs.smartrecruiters.com/${encodeURIComponent(identifier)}/${encodeURIComponent(id)}`,
    posted: job.releasedDate,
    description: '',
    tags: ['SmartRecruiters', job.department?.label, job.function?.label].map((tag) => String(tag ?? '').trim()).filter(Boolean),
    meta: [
      ...seniorityPairs(job.experienceLevel?.label ?? job.experienceLevel?.id ?? ''),
      ...metaPairs('employment_type', type.replace(/_/g, ' ')),
      ...metaPairs('industry', job.industry?.label ?? ''),
      ...metaPairs('category', job.function?.label ?? ''),
      ...metaPairs('department', job.department?.label ?? ''),
      ...metaPairs('language', job.language?.label ?? ''),
      ...(job.location?.hybrid ? metaPairs('workplace_type', 'hybrid') : job.location?.remote ? metaPairs('workplace_type', 'remote') : []),
      // The employer's own fields ("Brands", "Job Type", ...).
      ...(job.customField ?? []).slice(0, 15).map((field) => [metaKey(field.fieldLabel), String(field.valueLabel ?? '')] as [string, string]),
    ],
    lat: toCoordinate(job.location?.latitude),
    lon: toCoordinate(job.location?.longitude),
  }
}

async function fetchSmartRecruitersCompany(company: string, detailBudget: { remaining: number }): Promise<NormalizedPortalJob[]> {
  const normalized: NormalizedPortalJob[] = []
  for (let page = 0; page < SR_MAX_PAGES; page += 1) {
    if (page > 0 && isScrapeDeadlineReached()) break
    const url = `https://api.smartrecruiters.com/v1/companies/${encodeURIComponent(company)}/postings?limit=${SR_PAGE_SIZE}&offset=${page * SR_PAGE_SIZE}`
    const response = await fetchJson(url) as SrResponse
    const jobs = Array.isArray(response?.content) ? response.content : []
    for (const job of jobs) {
      const mapped = mapSrJob(company, job)
      if (!mapped) continue
      if (detailBudget.remaining > 0) {
        detailBudget.remaining -= 1
        mapped.description = await hydrateSmartRecruiterDescription(company, job, mapped.sourceUrl).catch(() => '')
      }
      normalized.push(mapped)
    }
    if (jobs.length < SR_PAGE_SIZE || (page + 1) * SR_PAGE_SIZE >= Number(response?.totalFound ?? 0)) break
  }
  return normalized
}

export async function fetchAllSmartRecruitersJobs(): Promise<ScrapedJob[]> {
  const envCompanies = parseCsvEnv(process.env.SR_COMPANIES)
  const companies = Array.from(new Set([
    ...(envCompanies.length > 0 ? envCompanies : DEFAULT_SR_COMPANIES),
    ...getDiscoveredCompanySlugs('smartrecruiters'),
  ]))
    .slice(0, DEFAULT_SR_MAX_COMPANIES)
  const detailBudget = { remaining: Math.max(0, Number(process.env.SR_MAX_DETAIL_FETCHES || DEFAULT_SR_MAX_DETAIL_FETCHES)) }

  const jobs = await scrapeBoards({
    source: 'SmartRecruiters',
    boards: companies,
    concurrency: Number(process.env.SR_CONCURRENCY || DEFAULT_SR_CONCURRENCY),
    fetchBoard: (company) => fetchSmartRecruitersCompany(company, detailBudget),
  })

  if (scrapedJobCount(jobs) > 0) {
    return jobs
  }

  // Fall back to endpoint list or Terra
  const direct = await fetchPortalJobsFromEndpointList({
    source: 'SmartRecruiters',
    envVar: 'SMARTRECRUITERS_FEED_ENDPOINTS',
  })
  if (direct.length > 0) return direct
  return fetchPortalFallbackJobs('SmartRecruiters', (url) => /smartrecruiters\.com/i.test(url))
}
