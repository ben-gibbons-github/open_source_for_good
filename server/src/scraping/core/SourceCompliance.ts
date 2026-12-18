// Which sources we may take jobs from, and on what conditions (ScrapingPolicy.md explains the rules).
// A component listed in BLOCKED_SOURCES never scrapes, no environment switch turns it back on, and
// its stored jobs and cached pages are deleted at startup (SourcePurge.ts). Only take one off the
// list with the source's written permission (or once its terms change), and say so in the entry's
// place in ScrapingPolicy.md. Each blocked scraper's files carry a "DISABLED" note at the top.
// PAUSED_SOURCES are sources whose terms may reach our use: not scraped and hidden from search, but
// kept until the question is answered. terms/SourceTerms.ts holds the terms we read for each source.
// Below the source lists: the employers we leave out (EMPLOYER_BLOCKS), and which sources' job pages
// are checked one by one for robots meta tags, Content-Signal and employer terms (pageSignals/).
import { TEST_POSTING_WHERE, TEST_WORD_TITLE_WHERE } from './TestPostings.js';

export type BlockedKind =
  /** The site's terms forbid scraping, copying or republishing its listings. */
  | 'terms'
  /** robots.txt rules out the pages the scraper needs. */
  | 'robots'
  /** An API whose terms our use doesn't meet (live-search only, registration, resold data). */
  | 'api-terms'
  /** A job board that hasn't offered its listings for reuse; needs its written permission. */
  | 'no-permission'
  /** The terms allow reuse on conditions we've chosen not to meet. */
  | 'conditions'
  /** The pages ask search engines not to index them (robots meta tag or X-Robots-Tag: noindex). */
  | 'noindex';

export interface BlockedSource {
  kind: BlockedKind;
  reason: string;
  /** Where the rule is written down. */
  evidence?: string;
}

const CHECKED = '2026-09-28';
const noPermission = (site: string, evidence?: string): BlockedSource => ({
  kind: 'no-permission',
  reason: `${site} is a job board that doesn't offer its listings for reuse; needs its written permission`,
  ...(evidence ? { evidence } : {}),
});

export const BLOCKED_SOURCES: Record<string, BlockedSource> = {
  // Terms forbid scraping or republishing (checked 2026-09-28).
  Arbeitsagentur: {
    kind: 'terms',
    reason: 'arbeitsagentur.de terms forbid robots, web spiders and similar tools, and using its interfaces other than as the BA intends; there is no official API',
    evidence: 'https://www.arbeitsagentur.de/nutzungsbedingungen',
  },
  JobBank: {
    kind: 'terms',
    reason: 'jobbank.gc.ca terms forbid any script, robot, spider, web crawler or screen scraper (its monthly open-data files are the licensed route)',
    evidence: 'https://www.jobbank.gc.ca/termsofuseemployer',
  },
  SchoolSpring: {
    kind: 'terms',
    reason: "PowerSchool's SchoolSpring terms forbid extracting data with bots and web crawlers",
    evidence: 'https://www.schoolspring.com/termsofuse',
  },
  K12JobSpot: {
    kind: 'terms',
    reason: 'k12jobspot.com terms forbid data mining, robots and similar data gathering tools',
    evidence: 'https://www.k12jobspot.com/TermsOfUse',
  },
  APEC: {
    kind: 'terms',
    reason: 'apec.fr terms forbid extracting a substantial part of its job offers (EU database right)',
    evidence: 'https://corporate.apec.fr/home/informations-legales-et-conditio.html',
  },
  Idealist: {
    kind: 'terms',
    reason: 'idealist.org terms forbid bots and scraping or republishing its listings',
    evidence: 'https://www.idealist.org/en/terms-of-service',
  },
  IdealistNonprofitJobs: {
    kind: 'terms',
    reason: 'idealist.org terms forbid bots and scraping or republishing its listings',
    evidence: 'https://www.idealist.org/en/terms-of-service',
  },
  IdealistVolunteerOpportunities: {
    kind: 'terms',
    reason: 'idealist.org terms forbid bots and scraping or republishing its listings',
    evidence: 'https://www.idealist.org/en/terms-of-service',
  },
  JobForGood: {
    kind: 'terms',
    reason: 'reads idealist.org, whose terms forbid bots and scraping or republishing its listings',
    evidence: 'https://www.idealist.org/en/terms-of-service',
  },
  NHSJobs: {
    kind: 'terms',
    reason: 'jobs.nhs.uk allows extracts for personal non-commercial use only; copying, republishing or displaying its content needs its prior written agreement',
    evidence: 'https://www.jobs.nhs.uk/candidate/acceptable-use',
  },
  MyCareersFuture: {
    kind: 'terms',
    reason: "Workforce Singapore's terms: site content may not be reproduced, republished or displayed without its prior written permission",
    evidence: 'https://employer.mycareersfuture.gov.sg/terms-of-use',
  },
  JobRoom: {
    kind: 'terms',
    reason: 'SECO holds the copyright in Job-Room/work.swiss job ads; reproducing them needs its prior written consent',
    evidence: 'https://www.arbeit.swiss/en/legal-information',
  },

  // robots.txt rules them out.
  UKG: { kind: 'robots', reason: 'robots.txt disallows */JobBoardView, the only way UKG boards list their jobs' },
  WorkforceAustralia: { kind: 'robots', reason: 'robots.txt disallows the whole site for crawlers other than named search engines' },
  LinkedInJobs: { kind: 'robots', reason: 'robots.txt disallows the guest jobs API' },

  // APIs whose terms our use doesn't meet.
  Careerjet: {
    kind: 'api-terms',
    reason: "Careerjet's API serves live searches: each call must carry the IP address and browser of the visitor who searched. Storing results in advance needs Careerjet's written permission",
    evidence: 'https://www.careerjet.com/partners/api/',
  },
  TheMuse: {
    kind: 'api-terms',
    reason: "The Muse's API terms require a registered app and forbid cloning its content; we'd been calling it unregistered",
    evidence: 'https://www.themuse.com/developers/api/v2/terms',
  },
  JSearch: { kind: 'api-terms', reason: 'resells listings gathered from Google for Jobs and job boards without their permission' },
  TheirStack: { kind: 'api-terms', reason: 'resells listings gathered from job boards without their permission' },

  // Job boards: only with the board's permission (or a feed it offers for reuse).
  ClimateBase: noPermission('climatebase.org'),
  HealthECareers: noPermission('healthecareers.com'),
  BioSpaceRSS: noPermission('BioSpace'),
  BioSpaceDataRSS: noPermission('BioSpace'),
  BioSpaceEngineerRSS: noPermission('BioSpace'),
  BioSpaceSoftwareRSS: noPermission('BioSpace'),
  BioTalentJobs: noPermission('biotalent.com'),
  PharmiwebRSS: noPermission('PharmiWeb.jobs'),
  PharmiwebDataRSS: noPermission('PharmiWeb.jobs'),
  PharmiwebEngineerRSS: noPermission('PharmiWeb.jobs'),
  PharmiwebSoftwareRSS: noPermission('PharmiWeb.jobs'),
  BuiltIn: noPermission('Built In'),
  BuiltInGreenTech: noPermission('Built In'),
  BuiltInHealthTech: noPermission('Built In'),
  BuiltInSocialImpact: noPermission('Built In'),
  EthicalJobs: noPermission('ethicaljobs.com.au'),
  MedDeviceJobs: noPermission('meddevicejobs.com'),
  PhysicsTodayMedicalImaging: noPermission('Physics Today Jobs'),
  ImpactPool: noPermission('impactpool.org'),
  ImpactOpportunity: noPermission('impactopportunity.org'),
  CharityVillage: noPermission('charityvillage.com'),
  CharityJob: noPermission('charityjob.co.uk'),
  CharityJobCreative: noPermission('charityjob.co.uk'),
  CharityVolunteerJobs: noPermission('charityjob.co.uk'),
  CharityPeople: noPermission('charitypeople.co.uk'),
  ArtsJobs: noPermission('Arts Council England ArtsJobs'),
  ArtJobs: noPermission('artjobs.com'),
  Museum: noPermission('the AAM job board'),
  GlobalJobs: noPermission('globaljobs.org'),
  GlobalJobsRSS: noPermission('globaljobs.org'),
  DevNetJobsStandard: noPermission('devnetjobs.org'),
  DevNetJobsHighlighted: noPermission('devnetjobs.org'),
  DevNetJobsHome: noPermission('devnetjobs.org'),
  EscapeTheCity: noPermission('escapethecity.org'),
  TechJobsForGood: noPermission('techjobsforgood.com'),
  WorkForGood: noPermission('workforgood.org'),
  EnvironmentJob: noPermission('environmentjob.co.uk'),
  '80kHours': noPermission('the 80,000 Hours job board'),
  Terra: noPermission('terra.do'),
  WorkingNomads: noPermission('workingnomads.com (its JSON feed is undocumented)', 'https://www.workingnomads.com/terms-and-conditions'),
  WorkingAmericaJobs: noPermission('Working America Jobs'),
  HigherEdJobs: noPermission('higheredjobs.com'),
  TeacherJobs: noPermission('the TeacherJobs board'),
  WeWorkRemotelyDesign: noPermission('We Work Remotely'),
  WeWorkRemotelyProgramming: noPermission('We Work Remotely'),
  WeWorkRemotelyCustomerSupport: noPermission('We Work Remotely'),
  WeWorkRemotelyProduct: noPermission('We Work Remotely'),
  WeWorkRemotelySalesMarketing: noPermission('We Work Remotely'),
  WeWorkRemotelyBusinessManagement: noPermission('We Work Remotely'),
  WeWorkRemotelyCopywriting: noPermission('We Work Remotely'),
  WeWorkRemotelyAllOther: noPermission('We Work Remotely'),
  RemoteCoRSS: noPermission('remote.co'),
  DynamiteJobsRSS: noPermission('dynamitejobs.com'),
  APHACareers: noPermission('the APHA career center'),
  JMIRCareers: noPermission('the JMIR careers board'),
  RSNACareerConnect: noPermission('RSNA Career Connect'),
  APICCareers: noPermission('the APIC career center'),
  ASHPCareerPharm: noPermission('ASHP CareerPharm'),
  ACCCareerCenter: noPermission('the ACC career center'),
  FACSSurgeryCareerConnection: noPermission('the ACS surgery career center'),
  Trellis: noPermission('jobs.trellis.net'),
  GeneralistIndeedRSS: noPermission('Indeed'),
  TradeJobs: noPermission('Indeed'),
  MedicalJobs: noPermission('Indeed'),
  GeneralistCraigslistRSS: noPermission('Craigslist'),

  // Found in the terms review of 2026-09-28 (see terms/SourceTerms.ts).
  Hireology: {
    kind: 'terms',
    reason: "Hireology's job pages link its Terms of Use, which make them part of its Site and forbid copying, distributing or republishing the Site's content without Hireology's written consent",
    evidence: 'https://www.hireology.com/terms',
  },
  Rippling: {
    kind: 'terms',
    reason: "Rippling's job boards link its User Terms, which bind site visitors and forbid extracting data from Rippling \"for use outside of the Rippling Services, including through automated tools... or as part of any data aggregation service\"",
    evidence: 'https://static-assets.ripplingcdn.com/legal/en-US/user_terms_of_service.html',
  },
  SmartRecruiters: {
    kind: 'terms',
    reason: "SmartRecruiters' Candidate Terms of Use forbid using \"automatic means to access content or data from other users\", and its postings API admits only LinkedIn's bot (robots.txt), so it controls who takes job postings by machine; reading the same postings from career pages would sidestep that",
    evidence: 'https://www.smartrecruiters.com/legal/terms-of-use/',
  },
  HelloWork: {
    kind: 'conditions',
    reason: "Hello Work allows reposting only if the site shows its operator's business name, address and phone number and names the operator on the pages that list its jobs; the site owner chose not to publish those (2026-09-28)",
    evidence: 'https://www.hellowork.mhlw.go.jp/info/sitepolicy.html',
  },
  Bamboo: {
    kind: 'noindex',
    reason: 'BambooHR marks every careers page, the job list and each job alike, <meta name="robots" content="noindex">: it asks search engines to keep its customers\' job pages out of search, and we are a job search engine (all 20 employers sampled on 2026-09-28)',
    evidence: 'https://armhc.bamboohr.com/careers/46',
  },
  HackerNewsWhoIsHiring: {
    kind: 'terms',
    reason: "Y Combinator's terms cover Hacker News (all ycombinator.com subdomains) and forbid scraping, copying or distributing its content except as expressly authorized; its API gives access, not a licence to republish",
    evidence: 'https://www.ycombinator.com/legal',
  },
};

export interface PausedSource {
  reason: string;
  evidence: string;
  /** What we'd need to hear (from the vendor or the site owner) to resume. */
  question: string;
}

/**
 * Sources on hold: their terms plausibly reach our use but not clearly, or we've chosen not to meet
 * their conditions yet. Nothing is scraped and search hides their jobs, but stored jobs are kept (the
 * purge skips them) so they return at once when the entry is deleted. Move an entry to
 * BLOCKED_SOURCES if the answer turns out to be no.
 */
export const PAUSED_SOURCES: Record<string, PausedSource> = {};

export const SOURCE_POLICY_CHECKED_ON = CHECKED;

/**
 * Sources whose jobs we take under a licence or API terms that grant reuse (open government data,
 * public-sector licences, partner APIs; terms/SourceTerms.ts quotes each). Those terms govern our use,
 * so the page checks in pageSignals/ skip their jobs: a job page's robots meta tag speaks to crawlers,
 * and the partners' links are tracked redirects that a check would count as clicks. Their descriptions
 * are shown as the licence or API gives them. Every other source's jobs are checked. RemoteOK's
 * category scrapers (RemoteOKDeveloper, ...) count as RemoteOK.
 */
export const LICENSED_SOURCES: ReadonlySet<string> = new Set([
  'EURES', 'Platsbanken', 'TaiwanJobs', 'TeachingVacancies', 'USAJobs', 'FranceTravail', 'CalCareers',
  'NAV', 'Adzuna', 'Jooble', 'JoobleV2', 'Reed', 'Himalayas', 'Remotive', 'JobicyRSS', 'ArbeitNow', 'GetOnBoard', 'RemoteOK', 'GitHubProjects',
]);

export function isLicensedSource(componentName: string): boolean {
  return LICENSED_SOURCES.has(componentName) || componentName.startsWith('RemoteOK');
}

/**
 * Employers' career sites (the platforms in scraping/ats/): besides the page checks every unlicensed
 * source gets, each employer's job page is read for links to its own terms, and an employer whose
 * terms forbid bots or reuse is left out (pageSignals/EmployerTerms.ts).
 */
export const EMPLOYER_SITE_SOURCES: ReadonlySet<string> = new Set([
  'Workday', 'OracleRecruiting', 'iCIMS', 'Greenhouse', 'Lever', 'Ashby', 'Workable', 'WorkableSearch', 'Breezy', 'Recruitee',
  'Personio', 'Teamtailor', 'Paylocity', 'AdpWorkforceNow', 'AdpMyJobs', 'Taleo', 'SuccessFactors', 'Phenom', 'Eightfold',
  'Avature', 'Jobvite', 'PageUp', 'BrassRing', 'Cornerstone', 'JazzHR', 'CareerPlug', 'ApplicantPro', 'Symplr', 'Pinpoint',
  'HealthcareSource', 'AppliTrack', 'EmployerSites', 'GreetingHR', 'HRMDirect', 'Freshteam', 'Homerun', 'Radancy', 'HiringThing', 'Softgarden',
]);

export type EmployerBlockKind =
  /** The employer's terms, linked from its job pages, forbid bots or reuse of the site's content. */
  | 'terms'
  /** The employer's career site asks search engines not to index it. */
  | 'noindex'
  /** The employer asked us to leave its jobs out. */
  | 'request';

/**
 * Employers whose jobs we leave out, found by hand or at their request (the page checks find the rest
 * and keep their own record: npm run pageSignals -- report). An employer is matched by its jobs' page
 * hosts within one source. Their jobs are deleted at startup and never saved again. To honour a removal
 * request, add an entry with kind 'request' (the Sources page promises to act within 2 business days).
 */
export interface EmployerBlock {
  employer: string;
  component: string;
  /** Hostnames of the employer's job pages (source_url). */
  hosts: string[];
  kind: EmployerBlockKind;
  reason: string;
  evidence: string;
  since: string;
}

const employerTerms = (employer: string, component: string, hosts: string[], reason: string, evidence: string): EmployerBlock => ({
  employer, component, hosts, kind: 'terms', reason, evidence, since: CHECKED,
});

export const EMPLOYER_BLOCKS: EmployerBlock[] = [
  employerTerms('Oracle', 'OracleRecruiting', ['eeho.fa.us2.oraclecloud.com'],
    'Oracle Recruiting\'s terms put its career site under the Oracle.com Terms of Use: "You agree not to use any robot, spider, scraper or other automated means to access the Site or any Oracle accounts, computer systems or networks without Oracle\'s express written permission."',
    'https://www.oracle.com/corporate/careers/terms-conditions/'),
  employerTerms('CenterPoint Energy', 'SuccessFactors', ['careers.centerpointenergy.com'],
    'Terms of use linked from its job pages: no "scraper, robot, bot, spider, data mining ... or any other automated device ... to access, acquire, copy, or monitor any portion of the Service"',
    'https://www.centerpointenergy.com/en-us/corporate/legal/terms-of-use'),
  employerTerms('Halliburton', 'SuccessFactors', ['jobs.halliburton.com'],
    'Terms linked from its job pages: personal, non-commercial use only, and no "page scrape, robot, spider, or other automatic script ... to access, acquire, copy, or monitor any portion of the Website"',
    'https://www.halliburton.com/en/about-us/corporate-governance/terms-and-conditions'),
  employerTerms('XPO', 'SuccessFactors', ['jobs.xpo.com'],
    'Terms linked from its job pages (they cover "all related sites"): no "spidering, screen scraping, database scraping ... or any other automatic means of ... obtaining or accessing any information from or through the Site"',
    'http://www.xpo.com/website-terms-use'),
  employerTerms('McCormick', 'SuccessFactors', ['careers.mccormick.com'],
    'Terms linked from its job pages: no "automated means to collect information or content ... robots, spiders, or scrapers, without our prior permission"; no copying without written consent',
    'https://www.mccormickcorporation.com/en/legal'),
  employerTerms('Consumers Energy', 'SuccessFactors', ['careers.consumersenergy.com'],
    'Terms linked from its job pages: no "spiders, robots, avatars or intelligent agents" to navigate or search the site; content may be copied for personal use only',
    'https://new.consumersenergy.com/terms-and-conditions'),
  employerTerms('New York Life', 'SuccessFactors', ['jobs.newyorklife.com'],
    'Terms linked from its job pages: the Properties are "for your personal non-commercial use only"',
    'https://www.newyorklife.com/about/privacy/terms-of-use/'),
  employerTerms('Bloomberg', 'Avature', ['bloomberg.avature.net'],
    'Terms linked from its job pages: no "scraper, robot, bot, spider, data mining ... to access, acquire, copy, or monitor any portion of the Service, any data or content found on or accessed through the Service"',
    'https://www.bloomberg.com/notices/tos/'),
  employerTerms('Asana', 'Greenhouse', ['www.asana.com', 'asana.com'],
    'Terms linked from the job pages we link to: no accessing "the Service and Websites by any means other than Asana\'s publicly supported interfaces (for example, \u201cscraping\u201d)"',
    'https://asana.com/terms'),
  employerTerms('Airbnb', 'Greenhouse', ['careers.airbnb.com'],
    'Terms linked from the job pages we link to: "Do not use bots, crawlers, scrapers or other automated means to access or collect data or other content from ... the Airbnb Platform"',
    'https://www.airbnb.com/terms'),
  employerTerms('Datadog', 'Greenhouse', ['careers.datadoghq.com'],
    'Terms linked from the job pages we link to: a licence to Datadog Content "solely for your personal, non-commercial use"',
    'https://www.datadoghq.com/legal/terms/'),
  employerTerms('360 Treasury Systems', 'Personio', ['360t.jobs.personio.de'],
    'Legal notice linked from its job pages: "Reproduction of information or data content, in particular the use of text (whether in full or in part) ... requires the prior approval of 360 Treasury Systems AG"',
    'https://www.360t.com/legal-notices-terms/'),
  employerTerms('Aily Labs', 'Personio', ['ailylabs.jobs.personio.de'],
    'Legal notice linked from its job pages: "Please don\'t copy, reproduce, modify, or distribute anything without our written permission"',
    'https://www.ailylabs.com/legal-notice'),
];

/**
 * Corrections to the automatic employer terms check (pageSignals/EmployerTerms.ts) after reading the
 * clause it flagged: the host's jobs are kept. Say why.
 */
export const EMPLOYER_TERMS_OVERRIDES: Array<{ component: string; host: string; why: string }> = [];

function urlHost(url: string): string {
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return '';
  }
}

/** The EMPLOYER_BLOCKS entry a job falls under, if any. */
export function getEmployerBlock(componentName: string, sourceUrl: string): EmployerBlock | undefined {
  const host = urlHost(sourceUrl);
  if (!host) return undefined;
  return EMPLOYER_BLOCKS.find((block) => block.component === componentName && block.hosts.includes(host));
}

export function getBlockedSource(componentName: string): BlockedSource | undefined {
  return Object.hasOwn(BLOCKED_SOURCES, componentName) ? BLOCKED_SOURCES[componentName] : undefined;
}

export function getPausedSource(componentName: string): PausedSource | undefined {
  return Object.hasOwn(PAUSED_SOURCES, componentName) ? PAUSED_SOURCES[componentName] : undefined;
}

/**
 * Stored jobs of kept sources that we may not keep: rows matching `where` (SQL over scraped_jobs,
 * payload in payload_json) are deleted at startup. `once` rules run a single time (a marker file
 * remembers it), for clean-ups whose condition later jobs could meet legitimately.
 */
export interface PartialPurgeRule {
  id: string;
  /** A scraper component, or '*' for every component's stored jobs. */
  component: string;
  where: string;
  reason: string;
  once?: boolean;
}

// Oracle development, test and demo tenants (OracleRecruitingAPI.ts skips them now): copies or made-up postings with
// links applicants can't use. Their hosts look like "eluq-dev19.fa...", "emcm-test.fa...", "fa-euzu-test-saasfaprod1.fa...".
const ORACLE_NON_PRODUCTION_WHERE = [
  ...['dev', 'test', 'tst', 'stage', 'uat'].flatMap((kind) => ['', '[0-9]', '[0-9][0-9]'].flatMap((digits) => [
    `https://*-${kind}${digits}.fa.*`, `https://*-${kind}${digits}-*.fa.*`,
  ])),
  'https://eubt.fa.*',
].map((pattern) => `json_extract(payload_json, '$.source_url') GLOB '${pattern}'`).join(' OR ');

export const PARTIAL_PURGE_RULES: PartialPurgeRule[] = [
  // Employers' test postings ("DO NOT APPLY - TEST REQ - ...", "Test Job 6390...": TestPostings.ts), in any source
  // ('*'). New ones aren't saved; these are the ones stored before (2026-10-04: 311 in the search index).
  {
    id: 'employer-test-postings',
    component: '*',
    where: TEST_POSTING_WHERE,
    reason: "employers' test postings (\"DO NOT APPLY - TEST REQ\", \"Test Job ...\"): not open jobs",
    once: true,
  },
  // Titles that are only the word "Test" (2026-10-08: 36 in the search index; TestPostings.ts).
  {
    id: 'employer-test-word-titles',
    component: '*',
    where: TEST_WORD_TITLE_WHERE,
    reason: 'job ads titled only "Test" (or "Test Position"): placeholders, not open jobs',
    once: true,
  },
  {
    id: 'chile-bne-partner-offers',
    component: 'ChileBNE',
    where: "json_extract(payload_json, '$.source_url') LIKE '%/ofertaEmpleoExterno/%'",
    reason: "other job boards' listings that BNE carries; we have no permission from those boards",
  },
  {
    id: 'jooble-detail-pages',
    component: 'Jooble',
    where: "length(json_extract(payload_json, '$.description')) > 300",
    reason: "descriptions read from jooble.org's own pages (its terms forbid bots); the API's snippets are 300 characters at most",
    once: true,
  },
  // Staffing pools on Freshteam that post one role per country or per language and city (2026-10-10: Simera's 1,000
  // "Client Support Specialist SA/BR/EG..." rows); both sites are out of data/ats-discovery/freshteam.txt.
  {
    id: 'freshteam-job-ad-pools',
    component: 'Freshteam',
    where: "json_extract(payload_json, '$.source_url') GLOB 'https://simera-talent.freshteam.com/*' OR json_extract(payload_json, '$.source_url') GLOB 'https://kalam.freshteam.com/*'",
    reason: 'staffing pools posting one role per country code or per language and city, not distinct openings',
    once: true,
  },
  {
    id: 'oracle-non-production-tenants',
    component: 'OracleRecruiting',
    where: ORACLE_NON_PRODUCTION_WHERE,
    reason: 'Oracle development, test and demo tenants: copies of live postings or made-up ones, with links applicants cannot use',
    once: true,
  },
  // Demo and test boards on hiring platforms (found 2026-10-02, the user said purge them): made-up postings, some copying
  // real employers' ads ("Zoo Keeper" on Lever's demo boards). Their lines left the discovery files the same day.
  {
    id: 'lever-demo-boards',
    component: 'Lever',
    where: "json_extract(payload_json, '$.source_url') LIKE 'https://jobs.lever.co/leverdemo%'",
    reason: "Lever's demo boards (leverdemo, leverdemo-8, leverdemo956): made-up postings",
    once: true,
  },
  {
    id: 'greenhouse-example-sandbox',
    component: 'Greenhouse',
    where: "json_extract(payload_json, '$.source_url') LIKE '%greenhouse.io/examplecorpsandbox/%'",
    reason: "Greenhouse's example sandbox board: made-up postings copying real employers' ads",
    once: true,
  },
  {
    id: 'ashby-test-board-reteam',
    component: 'Ashby',
    where: "json_extract(payload_json, '$.source_url') LIKE 'https://jobs.ashbyhq.com/reteam/%'",
    reason: 'an Ashby test board ("Test Board" text): made-up postings',
    once: true,
  },
  {
    id: 'taleo-staging-alberta',
    component: 'Taleo',
    where: "json_extract(payload_json, '$.source_url') LIKE 'https://stgalbertahs.taleo.net/%'",
    reason: "a Taleo staging tenant's copies of Covenant Health (Alberta) postings, not its live board",
    once: true,
  },
];

/**
 * Sources whose terms require listings to stay current: jobs the source stopped listing are deleted
 * once it has gone this long without them (measured from the newest sighting in that source, so a
 * paused scraper doesn't wipe everything). Hello Work: "取り消しになった求人は速やかに掲載を取りやめて
 * ください" (take withdrawn postings down promptly).
 */
export const UNLIST_WHEN_UNSEEN_MS: Record<string, number> = {
  HelloWork: 3 * 24 * 60 * 60 * 1000,
};

/**
 * Requests to these hosts (and their subdomains) are spaced at least this far apart, on top of any
 * robots.txt Crawl-delay, because the site's terms limit request rates.
 */
export const HOST_PACING_RULES: Array<{ domain: string; minIntervalMs: number; why: string }> = [
  {
    domain: 'adp.com',
    minIntervalMs: 5_000,
    why: "ADP's site terms: no more requests than a human could reasonably make in the same time",
  },
  {
    domain: 'index.commoncrawl.org',
    minIntervalMs: 3_000,
    why: "Common Crawl's index server asks not to be overloaded; we use it to find employers' career sites",
  },
  {
    domain: 'query.wikidata.org',
    minIntervalMs: 5_000,
    why: 'the Wikidata Query Service gives each client 60 seconds of query time a minute; we use it to find employers',
  },
  {
    domain: 'archive.org',
    minIntervalMs: 5_000,
    why: 'the Internet Archive rate-limits quick lookups; we read archived copies of a few terms pages',
  },
  {
    domain: 'careerplug.com',
    minIntervalMs: 1_500,
    why: 'CareerPlug answered 429 (rate limited) after ~700 job pages read four at a time (2026-10-02): one page at a steady pace instead',
  },
  {
    domain: 'apscareerportal.com',
    minIntervalMs: 1_500,
    why: "APS Career Portal is a CareerPlug white-label portal on the same servers: paced like careerplug.com (2026-10-10)",
  },
  {
    domain: 'r365hire.com',
    minIntervalMs: 1_500,
    why: "R365 Hire is a CareerPlug white-label portal on the same servers: paced like careerplug.com (2026-10-10)",
  },
  {
    domain: 'otrecruit.com',
    minIntervalMs: 1_500,
    why: "OT Recruit is a CareerPlug white-label portal on the same servers: paced like careerplug.com (2026-10-10)",
  },
  {
    domain: 'careinhomesjobs.com',
    minIntervalMs: 1_500,
    why: "CareInHomes Jobs is a CareerPlug white-label portal on the same servers: paced like careerplug.com (2026-10-10)",
  },
  {
    domain: 'hiringthing.com',
    minIntervalMs: 1_000,
    why: "HiringThing's career sites ({company}.hiringthing.com) share one platform: one job page a second across them (2026-10-10)",
  },
  {
    domain: 'verahr-hiring.com',
    minIntervalMs: 1_000,
    why: "VeraHR's dealer career sites run on HiringThing's platform: one job page a second across them (2026-10-10)",
  },
  {
    domain: 'prismhr-hire.com',
    minIntervalMs: 1_000,
    why: "PrismHR's client career sites run on HiringThing's platform: one job page a second across them (2026-10-10)",
  },
  {
    domain: 'softgarden.io',
    minIntervalMs: 1_000,
    why: "Softgarden's career sites ({customer}.softgarden.io) share one platform: one request a second across them (2026-10-10)",
  },
  {
    domain: 'greetinghr.com',
    minIntervalMs: 1_000,
    why: "GreetingHR's career sites ({sub}.career.greetinghr.com) answered 403 after ~600 pages read four at a time (2026-10-10): one request a second across them",
  },
  // Platforms whose customers' sites EmployerSites reads (2026-10-10). Their sites share one server, and several platforms
  // surveyed that day (GreetingHR, Traffit, Manatal, umantis) began refusing us at a few requests a second across their
  // sites: these keep each platform's whole share of a run to a steady pace.
  { domain: 'feed.homerun.co', minIntervalMs: 1_000, why: "Homerun's job feeds all come from one host: a steady pace" },
  { domain: 'applicantstack.com', minIntervalMs: 300, why: "ApplicantStack's career sites share one platform: a steady pace across them" },
  { domain: 'onlyfy.jobs', minIntervalMs: 500, why: "onlyfy's career sites share one platform (robots.txt Crawl-delay 1 per site): a steady pace across them" },
  { domain: 'rexx-systems.com', minIntervalMs: 500, why: "rexx's career portals share one platform: a steady pace across them" },
  { domain: 'dvinci-easy.com', minIntervalMs: 500, why: "d.vinci's career sites share one platform: a steady pace across them" },
  { domain: 'dvinci.de', minIntervalMs: 500, why: "d.vinci's career sites share one platform: a steady pace across them" },
];

export interface OperatorContact {
  name: string;
  address: string;
  phone: string;
  email: string;
}

/** The site operator's details for the Contact page (server/.env: SITE_OPERATOR_*). */
export function getOperatorContact(): OperatorContact {
  const read = (key: string) => String(process.env[key] ?? '').trim();
  return {
    name: read('SITE_OPERATOR_NAME'),
    address: read('SITE_OPERATOR_ADDRESS'),
    phone: read('SITE_OPERATOR_PHONE'),
    email: read('SITE_CONTACT_EMAIL'),
  };
}

/**
 * Sources whose jobs search leaves out: paused sources, and ones whose display conditions aren't met
 * yet (Hello Work lets sites repost its listings only if they show the operator's business name,
 * address and phone number).
 */
export function getHiddenComponents(): Set<string> {
  const contact = getOperatorContact();
  // Paused sources' stored jobs stay out of search until their question is answered.
  const hidden = new Set<string>(Object.keys(PAUSED_SOURCES));
  if (!contact.name || !contact.address || !contact.phone) hidden.add('HelloWork');
  return hidden;
}
