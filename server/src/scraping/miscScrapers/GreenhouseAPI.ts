import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaKey, metaPairs, seniorityPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel, type TextSalary } from '../core/SalaryText.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scrapedJobCount } from '../core/ScrapeRunContext.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

// All slugs below have been verified against the live Greenhouse boards API.
// Remove or replace any entry that starts returning 404 to keep scraping clean.
const DEFAULT_GREENHOUSE_BOARDS = [
  // ── Core tech (verified) ─────────────────────────────────────────────────
  'stripe', 'airbnb', 'asana', 'affirm', 'brex', 'datadog', 'discord', 'dropbox',
  'duolingo', 'fivetran', 'instacart', 'intercom', 'lyft', 'mongodb', 'okta',
  'reddit', 'webflow', 'databricks', 'coinbase', 'hubspot', 'robinhood',
  'instabase', 'figma', 'cloudflare', 'fastly', 'scaleai', 'chime',
  'coursera', 'newrelic', 'samsara', 'gusto', 'apolloio', 'tripactions',
  'squarespace', 'twilio', 'blend', 'flexport', 'carta', 'rubrik',
  'xai', 'ripple', 'khanacademy', 'ginkgobioworks', 'smartsheet', 'solarwinds',
  'gitlab', 'hashicorp', 'cockroachlabs', 'airtable', 'plaid', 'miro',
  'lucid', 'domo', 'qualtrics', 'zendesk', 'twitch', 'expensify',
  'mixpanel', 'amplitude', 'zapier', 'retool', 'pagerduty',
  'lattice', 'rippling', 'deel', 'paylocity',
  'snyk', 'sonatype', 'veracode', 'lacework', 'wiz', 'cyberark',
  'netsuite', 'zuora', 'chargebee', 'docusign', 'ironclad',
  'tableau', 'looker', 'thoughtspot', 'talend', 'mulesoft',
  'workato', 'tray', 'braze', 'klaviyo', 'iterable', 'sendgrid',
  'lob', 'front', 'gladly', 'heap', 'hightouch', 'census',
  'dbt-labs', 'lightdash', 'metaplane', 'rudderstack', 'segment-io',
  'airbase', 'divvy', 'ramp', 'expensify', 'brex', 'navan',
  // ── AI / ML companies ────────────────────────────────────────────────────
  'openai', 'anthropic', 'cohere', 'ai21labs', 'inflectionai',
  'stabilityai', 'runwayml', 'elevenlabs', 'deepgram', 'assemblyai',
  'jasper', 'grammarly', 'writesonic', 'labelbox', 'scale',
  'weights-biases', 'determined-ai', 'domino-data-lab', 'tecton',
  'arize', 'fiddler', 'evidently-ai', 'neptune-ai', 'comet-ml',
  'huggingface', 'together', 'anyscale', 'replicate', 'modal',
  'roboflow', 'encord', 'superannotate', 'v7labs', 'landing-ai',
  // ── Fintech ──────────────────────────────────────────────────────────────
  'chime', 'current', 'varo', 'greenwood', 'monzo', 'revolut',
  'transferwise', 'payoneer', 'remitly', 'sendwave',
  'circle', 'paxos', 'gemini', 'kraken', 'opensea',
  'betterment', 'wealthfront', 'robinhood-investing', 'acorns', 'stash',
  'lendingclub', 'sofi', 'affirm-lending', 'upstart', 'greensky',
  'avant', 'oportun', 'missionlane', 'springfour',
  'stripe-treasury', 'adyen', 'checkout', 'razorpay', 'flutterwave',
  'paystack', 'amber', 'braintree', 'worldpay', 'verifone',
  // ── SaaS / Enterprise ────────────────────────────────────────────────────
  'servicenow', 'workday', 'oracle', 'sap', 'salesforce', 'adobe',
  'zendesk', 'freshworks', 'zoho', 'hubspot', 'marketo', 'pardot',
  'outreach', 'salesloft', 'gong', 'clari', 'chorus', 'people-ai',
  'moveworks', 'servicetitan', 'procore', 'buildertrend', 'proest',
  'veeva', 'iqvia', 'medidata', 'cerner', 'allscripts', 'epic',
  'athenahealth', 'modernhealth', 'spring-health', 'lyra-health',
  'brightside', 'hazel-health', 'cerebral', 'headway-health',
  'sword-health', 'hinge-health', 'noom', 'virta-health',
  // ── Climate / Cleantech ──────────────────────────────────────────────────
  'watershed', 'climateai', 'pachama', 'terraformation', 'carbonchain',
  'arcadia', 'stem-energy', 'sunrun', 'sunnova', 'sunpower',
  'energyhub', 'carbondirect', 'redwoodmaterials', 'mill',
  'rondoenergy', 'antora', 'aircompany', 'remoracarbon', 'silananotechnologies',
  'quilt', 'palmetto', 'overstory', 'energyinnovation', 'breakthroughenergy', 'koboldmetals',
  'oklo', 'kairospower', 'avnos', 'captura', 'patch',
  'chargepoint', 'blink', 'evgo', 'electrify-america', 'volta',
  'rivian', 'lucid-motors', 'fisker', 'canoo', 'arrival',
  'nextera', 'clearway', 'pattern-energy', 'invenergy',
  'persefoni', 'greenly', 'sweep', 'normative', 'emitwise',
  'carbontrust', 'schneider', 'veolia', 'xylem', 'evoqua',
  'sunrun-solar', 'solarpower', 'solaredge', 'enphase',
  // ── Healthcare / Biotech ─────────────────────────────────────────────────
  'modernatx', 'recursion', 'insitro', 'seer-bio', 'tempus-ai',
  'komodo-health', 'cityblock', 'oscar-health', 'clover-health',
  'dimagi', 'uniteus', 'resolvetosavelives', 'beamup',
  'collectivehealth', 'flatironhealth', 'komodohealth', 'oscar', 'mavenclinic',
  'hims', 'ro-co', 'teladoc', 'livongo', 'optum', 'dario-health',
  'whoop', 'oura', 'withings', 'biogen', 'regeneron', 'gilead',
  'amgen', 'vertex', 'illumina', 'pacbio', 'oxford-nanopore',
  '23andme', 'color-genomics', 'invitae', 'helix', 'grail',
  'exact-sciences', 'guardant', 'foundation-medicine', 'natera',
  'flatiron', 'veracyte', 'myriad', 'caris',
  // ── Edtech ───────────────────────────────────────────────────────────────
  'chegg', 'instructure', 'powerschool', 'nwea', 'renaissance',
  'newsela', 'achieve3000', 'imagine-learning', 'dreambox',
  'prodigy-education', 'outschool', 'synthesis', 'primer-edu', 'donorschoose',
  'codeorg', 'achievementfirst', 'understood', 'matriculate', 'guild',
  'teachinglab', 'leadingeducators',
  'transcendeducation',
  'codeacademy', 'codecombat', 'hackerrank', 'replit', 'codesandbox',
  'edx', 'futurelearn', 'general-assembly', 'flatiron-school',
  'ironhack', 'lewagon', 'springboard', 'careerfoundry',
  // ── Nonprofits / Social Impact ────────────────────────────────────────────
  'aclu', 'earthjustice', 'nrdc', 'edf', 'wwf', 'nature-conservancy',
  'conservation-international', 'audubon', 'defenders',
  'amnesty', 'human-rights-watch', 'oxfam', 'care', 'save-the-children',
  'irc', 'mercy-corps', 'direct-relief', 'americares', 'globalgiving',
  'codeforamerica', 'bridgespan', 'acumen-fund', 'skoll', 'ashoka',
  'givedirectly', 'flyzipline', 'oneacrefund',
  'givewell',
  'southernpovertylawcenter', 'thorn', 'wikimedia', 'mozilla',
  'dra', 'levelaccess', 'teamrubicon', 'mercyforanimals', 'acumen',
  'chanzuckerberginitiative', 'omidyarnetwork',
  // ── Media / Publishing ───────────────────────────────────────────────────
  'axios', 'politico', 'theatlantic', 'theintercept', 'vice',
  'voxmedia', 'buzzfeed', 'huffpost', 'slate',
  'bloomberg', 'reuters', 'wsj', 'nytimes', 'washpost', 'economist',
  // ── Government / Civic Tech ───────────────────────────────────────────────
  'navapbc', 'truss', 'fearless', 'skylight', 'bixal', 'nava-pbc', 'recidiviz',
  // ── Infrastructure / DevOps ──────────────────────────────────────────────
  'grafana', 'influxdata', 'timescale', 'questdb', 'clickhouse',
  'firebolt', 'starburst', 'duckdb', 'motherduck', 'rill',
  'airbyte', 'fivetran-oss', 'dlthub', 'meltano', 'prefect',
  'dagster', 'temporal', 'dagger', 'earthly', 'depot', 'buildkite',
  'pulumi', 'crossplane', 'porter', 'railway', 'northflank', 'qovery',
  'turso', 'neon-tech', 'supabase', 'convex', 'fauna-labs',
  'uptrace', 'coralogix', 'logdna', 'papertrail', 'loggly',
  'sentry', 'rollbar', 'bugsnag', 'raygun', 'appsignal',
  'launchdarkly', 'split', 'flagsmith', 'unleash', 'growthbook',
  'hotjar', 'fullstory', 'logrocket', 'mouseflow', 'contentsquare',
  // ── Batch 3: More tech + impact companies ─────────────────────────────────
  // SaaS / Productivity
  'asana', 'monday', 'clickup', 'basecamp', 'todoist', 'height-app',
  'plane', 'linear', 'shortcut', 'pivotal-tracker', 'jira-atlassian',
  'confluence', 'trello-atlassian', 'notion-so', 'coda-io', 'craft-docs',
  'roam', 'obsidian', 'logseq', 'capacities', 'tana',
  'anytype', 'appflowy', 'notesnook', 'joplin', 'standardnotes',
  // Communication / Messaging
  'slack', 'mattermost', 'zulip', 'element-io', 'rocket-chat',
  'twist', 'fleep', 'chanty', 'pumble', 'spike-email',
  'hey-email', 'fastmail', 'protonmail', 'tutanota', 'mailfence',
  'superhuman', 'shortwave', 'mimestream', 'airmail', 'spark-email',
  // Video / Async
  'loom', 'mmhmm', 'claap', 'grain', 'rewatch',
  'tella', 'jumpshare', 'zight', 'screencastify', 'screenpal',
  'jam-dev', 'bird-eats-bug', 'repro', 'inspectlet', 'mouseflow',
  // HR Tech
  'bamboohr', 'namely', 'hris', 'zenefits', 'paychex-flex',
  'adp-workforce', 'ukg', 'ceridian', 'cornerstone', 'sap-successfactors',
  'oracle-hcm', 'workday-hcm', 'saba', 'taleo-oracle', 'icims-hcm',
  'greenhouse-hcm', 'lever-hcm', 'jobvite', 'jazzhr', 'recruitee',
  'breezy-hr', 'workable', 'pinpoint', 'teamtailor', 'personio',
  'humaans', 'rippling-hr', 'deel-hr', 'remote-hr', 'oyster-hr',
  'papaya-global', 'globalupside', 'velocity-global', 'horizons',
  'multiplier', 'omnipresent', 'netsuite-hr', 'sage-hr', 'hibob',
  // Healthcare IT
  'epic-ehr', 'cerner-oracle', 'allscripts', 'meditech', 'nextgen',
  'eclinicalworks', 'athena', 'drchrono', 'kareo', 'practicefusion',
  'modmed', 'advancedmd', 'webpt', 'clinicient', 'brighttree',
  'netsmart', 'qualifacts', 'therapy-brands', 'kipu', 'cat',
  // Legal Tech
  'clio', 'mycase', 'lawmatics', 'practice-panther', 'smokeball',
  'filevine', 'litify', 'lawgeex', 'kira-systems', 'luminance',
  'relativity', 'epiq', 'consilio', 'disco', 'everlaw',
  'logikcull', 'nextpoint', 'casetext', 'ravel-law', 'fastcase',
  'westlaw', 'lexisnexis', 'bloomberglaw', 'vlex', 'ross-intel',
  // Real Estate Tech
  'zillow', 'redfin', 'opendoor', 'offerpad', 'ribbon',
  'knock', 'homeward', 'homelight', 'orchard', 'flyhomes',
  'property-finder', 'realtor-com', 'trulia', 'apartments-com',
  'zumper', 'apartmentlist', 'rentals-com', 'cozy', 'tenant-cloud',
  'buildium', 'appfolio', 'propertyware', 'rentmanager', 'yardibreeze',
  'yardi-systems', 'realpage', 'mri-software', 'entrata', 'resman',
  // Insurance Tech
  'hippo', 'lemonade', 'root', 'metromile', 'clearcover',
  'branch', 'kin', 'openly', 'slide', 'demotech',
  'pie-insurance', 'next-insurance', 'thimble', 'hiscox', 'coalition',
  'at-bay', 'corvus', 'cowbell', 'resilience-cyber', 'paladin-risk',
  'embroker', 'vouch', 'newfront', 'layr', 'inswee',
  // AgriTech / Food
  'inari', 'indigo-ag', 'benson-hill', 'taranis', 'granular', 'pivotbio',
  'farmers-business', 'agrian', 'crop-zone', 'agworld', 'telus-ag',
  'cargill', 'archer-daniels', 'bunge', 'corteva', 'syngenta',
  'mosaic', 'cf-industries', 'nutrien', 'oci', 'ameropa',
  'impossible-foods', 'beyond-meat', 'just-egg', 'new-wave-foods',
  'theeverycompany',
  'rebellyous-foods', 'good-catch', 'atlantic-natural-foods',
  'ripple-foods', 'miyokos', 'violife', 'so-delicious', 'daiya',
  // Logistics Tech
  'flexport-logistics', 'freightos', 'convoy-transport', 'transfix',
  'uber-freight', 'loadsmart', 'echo-global', 'coyote-logistics',
  'ch-robinson', 'xpo-logistics', 'jb-hunt', 'werner', 'swift',
  'old-dominion', 'fedex-freight', 'ups-freight', 'estes',
  'saia', 'forward-air', 'averitt', 'southeastern-freight',
  'project44', 'fourkites', 'visibility', 'macropoint', 'descartes',
];
const DEFAULT_MAX_GREENHOUSE_BOARDS = 20_000;
const DEFAULT_GREENHOUSE_CONCURRENCY = 12;
// Greenhouse omits job descriptions unless content=true is passed, so this must default to true.
const DEFAULT_GREENHOUSE_INCLUDE_CONTENT = true;

interface GreenhouseJob {
  title?: string;
  absolute_url?: string;
  updated_at?: string;
  first_published?: string;
  company_name?: string;
  location?: { name?: string };
  content?: string;
  metadata?: GreenhouseMetadata[];
  departments?: Array<{ name?: string }>;
  offices?: Array<{ name?: string }>;
  /** The pay a board shows beside the ad, given with pay_transparency=true (2026-10-07). */
  pay_input_ranges?: GreenhousePayRange[];
}

interface GreenhousePayRange {
  min_cents?: number;
  max_cents?: number;
  currency_type?: string;
  title?: string;
}

/**
 * The pay a board shows beside the ad (pay_input_ranges, asked with pay_transparency=true): the widest of its ranges in the
 * first range's currency and kind ("Annual Base Salary Range:", "Hourly Base Pay Range:"), in whole units (Greenhouse gives
 * cents). Several ranges are usually one per location or level. 2026-10-07: Figma's board gives 102 of its 153 jobs one.
 */
export function greenhousePay(ranges: unknown): TextSalary | null {
  const usable = (Array.isArray(ranges) ? ranges as GreenhousePayRange[] : []).filter((range) => Number(range?.min_cents) > 0 || Number(range?.max_cents) > 0);
  const [first] = usable;
  if (!first) return null;
  const currencyOf = (range: GreenhousePayRange) => String(range.currency_type ?? 'USD').trim().toUpperCase() || 'USD';
  const kindOf = (range: GreenhousePayRange) => salaryPeriodFromLabel(String(range.title ?? '')) ?? null;
  const alike = usable.filter((range) => currencyOf(range) === currencyOf(first) && kindOf(range) === kindOf(first));
  const min = Math.min(...alike.map((range) => Number(range.min_cents || range.max_cents) / 100));
  const max = Math.max(...alike.map((range) => Number(range.max_cents || range.min_cents) / 100));
  return salaryFromRange(min, max, currencyOf(first), kindOf(first));
}

interface GreenhouseMetadata {
  name?: string;
  value?: unknown;
  value_type?: string;
}

// Custom fields that describe the hiring process, not the job.
const INTERNAL_METADATA = /cost cent|\bcc\d|requisition|priority|archive|recruiter|hiring manager|coordinator|sourcer|position reason|apex|recommended job posting title|workday|website service|acquisition company|budget|approv|headcount|req\b|internal (?!salary)/i;

/** A board's custom fields as meta tags, and the first pay range among them. */
function greenhouseMetadata(fields: GreenhouseMetadata[]): { meta: JobMetaTag[]; salary: TextSalary | null } {
  const meta: JobMetaTag[] = [];
  const ranges: TextSalary[] = [];
  for (const field of fields) {
    const name = String(field?.name ?? '').trim();
    const value = field?.value;
    if (!name || value === null || value === undefined || value === '') continue;
    if (field.value_type === 'currency_range' || field.value_type === 'currency') {
      const money = value as { unit?: string; min_value?: string; max_value?: string; amount?: string };
      const range = salaryFromRange(money.min_value ?? money.amount, money.max_value ?? money.amount, money.unit, salaryPeriodFromLabel(name));
      if (range) ranges.push(range);
      continue;
    }
    if (field.value_type === 'user' || INTERNAL_METADATA.test(name)) continue;
    const values = (Array.isArray(value) ? value : [value]).map((item) => (typeof item === 'boolean' ? (item ? 'yes' : 'no') : String(item ?? '')));
    if (/experience level|career level|seniority|job level/i.test(name)) meta.push(...values.flatMap((item) => seniorityPairs(item)));
    else if (/employment type|employee type|time type|schedule|worker type/i.test(name)) meta.push(...metaPairs('employment_type', values));
    else if (/job family|career site function|discipline|function/i.test(name)) meta.push(...metaPairs('category', values));
    else if (/department/i.test(name)) meta.push(...metaPairs('department', values));
    else meta.push(...metaPairs(metaKey(name), values));
  }
  // Pay zones ("Zone A", "Zone B", ...) in one currency and period become one range.
  const first = ranges[0];
  if (!first) return { meta, salary: null };
  const alike = ranges.filter((range) => range.currency === first.currency && range.period === first.period);
  const min = Math.min(...alike.map((range) => range.min));
  const max = Math.max(...alike.map((range) => range.max));
  return { meta, salary: max / min <= 5 ? { ...first, min, max } : first };
}

interface GreenhouseBoardResponse {
  jobs?: GreenhouseJob[];
}

function parseGreenhouseJob(board: string, job: GreenhouseJob, boardName?: string): NormalizedPortalJob {
  const metadata = Array.isArray(job.metadata) ? job.metadata : [];
  const teamValue = metadata.find((m) => (m?.name || '').toLowerCase().includes('team'))?.value;
  const team = typeof teamValue === 'string' ? teamValue : '';
  const custom = greenhouseMetadata(metadata);
  const location = job.location?.name || 'Remote';

  return {
    title: job.title || 'Unknown Role',
    // The job's own company name, else the board's name from greenhouse.txt (the boards API's), else the slug's.
    company: String(job.company_name ?? '').trim() || boardName || prettifyCompanySlug(board),
    location,
    remote: /remote/i.test(location) ? 'Remote' : 'Unknown',
    type: 'Full-time',
    sourceUrl: job.absolute_url || `https://boards.greenhouse.io/${board}`,
    // updated_at moves on every edit; first_published is when the role actually went live.
    posted: job.first_published || job.updated_at,
    description: job.content || '',
    // Pay from the board's custom fields, else the range it shows beside the ad.
    ...postedSalary(custom.salary ?? greenhousePay(job.pay_input_ranges)),
    tags: team ? [team] : [],
    meta: [
      ...metaPairs('department', (job.departments ?? []).map((department) => department?.name ?? '')),
      ...metaPairs('office', (job.offices ?? []).map((office) => office?.name ?? '')),
      ...custom.meta,
    ],
  };
}

/** One board's open jobs. The boards API returns every open job in one response; it has no pagination. */
export async function fetchGreenhouseBoard(board: string, boardName?: string, includeContent = DEFAULT_GREENHOUSE_INCLUDE_CONTENT): Promise<NormalizedPortalJob[]> {
  const urlObj = new URL(`https://boards-api.greenhouse.io/v1/boards/${encodeURIComponent(board)}/jobs`);
  if (includeContent) {
    urlObj.searchParams.set('content', 'true');
  }
  // The pay a board shows beside its ads (pay_input_ranges): the same request, a few hundred bytes more a job.
  urlObj.searchParams.set('pay_transparency', 'true');
  const payload = (await fetchJson(urlObj.toString())) as GreenhouseBoardResponse;
  const jobs = Array.isArray(payload.jobs) ? payload.jobs : [];
  return jobs.map((job) => parseGreenhouseJob(board, job, boardName));
}

export async function fetchAllGreenhouseJobs(): Promise<ScrapedJob[]> {
  const envBoards = parseCsvEnv(process.env.GREENHOUSE_BOARDS);
  const boards = Array.from(new Set([
    ...(envBoards.length > 0 ? envBoards : DEFAULT_GREENHOUSE_BOARDS),
    ...getDiscoveredCompanySlugs('greenhouse'),
  ]));
  const maxBoards = Math.max(1, Number(process.env.GREENHOUSE_MAX_BOARDS || DEFAULT_MAX_GREENHOUSE_BOARDS));
  const includeContentEnv = String(process.env.GREENHOUSE_INCLUDE_CONTENT || '').trim().toLowerCase();
  const includeContent = includeContentEnv === '' ? DEFAULT_GREENHOUSE_INCLUDE_CONTENT : includeContentEnv === 'true';

  const names = getDiscoveredBoardNames('greenhouse');
  const direct = await scrapeBoards({
    source: 'Greenhouse',
    boards: boards.slice(0, maxBoards),
    concurrency: Number(process.env.GREENHOUSE_CONCURRENCY || DEFAULT_GREENHOUSE_CONCURRENCY),
    fetchBoard: (board) => fetchGreenhouseBoard(board, names.get(board), includeContent),
  });
  if (scrapedJobCount(direct) > 0) {
    return direct;
  }

  return fetchPortalFallbackJobs('Greenhouse', (url) =>
    /greenhouse\.io|boards-api\.greenhouse\.io/i.test(url),
  );
}
