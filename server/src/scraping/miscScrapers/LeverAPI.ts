import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { getDiscoveredCompanySlugs, readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scrapedJobCount } from '../core/ScrapeRunContext.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

const DEFAULT_LEVER_BOARDS = [
  // ── Existing ─────────────────────────────────────────────────────────────
  'palantir', 'anduril', 'calendly', 'figma', 'gusto', 'improbable', 'mixpanel',
  'postman', 'procore', 'rippling', 'scaleai', 'seekout', 'thoughtspot', 'udemy',
  'wealthfront', 'ziprecruiter', 'vanta', 'amplitude', 'netlify', 'coinbase',
  'brex', 'attentive', 'checkr', 'benchling', 'klarna', 'headway', 'mavenclinic',
  'notion', 'opendoor', 'samsara', 'snyk', 'tripactions', 'reddit', 'robinhood',
  'squarespace', 'discord', 'doordash', 'ramp', 'scale', 'afresh',
  'thousandeyes', 'udacity', 'zapier', 'zipline', 'whatnot', 'openai', 'notco',
  // ── Tech unicorns & growth-stage ─────────────────────────────────────────
  'airtable', 'brex', 'canva', 'chime', 'clubhouse', 'cohere',
  'contentful', 'databricks', 'deel', 'deepl', 'deepmind', 'divvy',
  'duolingo', 'elastic', 'faire', 'fastly', 'figma', 'flutterwave',
  'foundationmedical', 'freshworks', 'gofundme', 'hashicorp', 'heap',
  'highspot', 'hippo', 'hopin', 'hubspot', 'ikigai', 'illumio',
  'ironclad', 'iterable', 'jellyfish', 'joinhandshake', 'jumpcloud',
  'kandji', 'karat', 'katana', 'kindbody', 'knowbe4', 'labelbox',
  'lacework', 'launchdarkly', 'lattice', 'lob', 'logz', 'lucid',
  'lunchr', 'mabl', 'madrona', 'mambu', 'mango', 'matterport',
  'metaverse', 'mindstamp', 'mindsdb', 'modern-treasury', 'mollie',
  'mux', 'navan', 'nextdoor', 'niantic', 'niche', 'northone',
  'notarize', 'nova', 'now', 'nuvolo', 'oastel', 'observe',
  'occupier', 'offchain', 'okendo', 'onestream', 'opentable',
  'ordermark', 'orca-security', 'outlier', 'outschool', 'packet',
  'pagerduty', 'paigo', 'patreon', 'pave', 'paytient', 'pendo',
  'pennylane', 'pipl', 'playvs', 'podium', 'pond', 'poshmark',
  'primary', 'printify', 'prismatic', 'productboard', 'projectronin',
  'prokeep', 'proposify', 'prose', 'prosperoware', 'publicis',
  'pulley', 'puppeteer', 'purview', 'qatalog', 'qualified',
  'qualia', 'quantive', 'quartic', 'qubit', 'queryon', 'quest',
  'queue', 'quickbase', 'quickbooks', 'quill', 'quinstreet',
  'qumulo', 'quora', 'quotapath', 'r3', 'radar', 'radiant',
  'radiology', 'raizen', 'rallybright', 'rangewater', 'rapyd',
  'realPage', 'recombee', 'recurly', 'redux', 'refraction',
  'relay-fi', 'reforge', 'render', 'rentlogic', 'replicated',
  'resin', 'resource', 'restorehealth', 'retently', 'retool',
  'revenuecat', 'ridgeline', 'rightway', 'ripple', 'riskified',
  'roadie', 'robinhood', 'rocket', 'rockset', 'rollbar', 'roofstock',
  'roquette', 'rossum', 'routemaster', 'rubikloud', 'runn', 'rutter',
  // ── AI / ML infrastructure ────────────────────────────────────────────────
  'adept', 'adeptai', 'aisera', 'aiware', 'akira', 'alchemy',
  'aleph-alpha', 'aleph', 'alexis', 'algorithmia', 'alida',
  'allganize', 'allm', 'alloy', 'allocate', 'allvit', 'alma',
  'almawave', 'almundo', 'alnylam', 'aloft', 'along', 'alora',
  'alongside', 'alph', 'alphafold', 'alphasense', 'alphasights',
  'altana', 'altarum', 'altiostar', 'altis', 'altium', 'altland',
  'comet-ml', 'determined-ai', 'domino-data-lab', 'dvc', 'evidentlyai',
  'featureform', 'feast', 'fiddler-ai', 'flyte', 'galileo',
  'hamilton', 'hopsworks', 'humanloop', 'indexa', 'iterative',
  'lakefs', 'layer', 'lakeformation', 'metaflow', 'mlrun', 'neptune',
  'pachyderm', 'ploomber', 'prefect', 'prodigy', 'prowler',
  'rai', 'run-ai', 'sagemaker', 'spell', 'supervisely',
  'tecton', 'truefoundry', 'union-ai', 'vertex-ai', 'verta',
  'vetiver', 'voxel51', 'weights', 'zetane', 'ziflow',
  // ── Climate / impact startups ─────────────────────────────────────────────
  'ably', 'abraxas', 'accelerate', 'accion', 'acciona', 'accord',
  'accountable', 'accuweather', 'acer', 'aces', 'acr', 'acumen',
  'adadot', 'adamant', 'adapthealth', 'adaptive', 'adaptone',
  'addex', 'addepar', 'adeo', 'adeptlp', 'adient', 'adipose',
  'adl', 'adm', 'adobe', 'adp', 'adrev', 'adroll',
  'aestus', 'afar', 'affiliate', 'affinity', 'affinitybridge',
  'affirmed', 'affirmhealth', 'afiniti', 'aforza', 'agave',
  'agencyanalytics', 'agentero', 'agentsync', 'agile', 'agilemd',
  'agios', 'agira', 'agis', 'agmatix', 'agni', 'agora',
  'brightmark', 'solugen', 'optera', 'c3ai', 'persefoni',
  'greenly', 'sweep', 'normative', 'emitwise', 'plan-a',
  'voltus', 'charmindustrial', 'sila', 'cfsenergy',
  'cloverly', 'patch', 'terrapass', 'south-pole', 'climeaction',
  'sinai-technologies', 'carbontrust', 'carboncure', 'carbonfuture',
  'carbonhound', 'carbonfact', 'carbonsink', 'carbonx', 'treeapp',
  'ecologi', 'terratoken', 'pachama', 'terraformation', 'terrawatch',
  'nori', 'puro-earth', 'registry', 'climate-vault', 'verra',
  'gold-standard', 'american-carbon-registry', 'climate-action-reserve',
  // ── Health / wellness ─────────────────────────────────────────────────────
  'abiomed', 'abilisense', 'abiomed', 'abitibi', 'abivax', 'able',
  'ableto', 'abode', 'abodus', 'abpmp', 'abstracta', 'absa',
  'hims-and-hers', 'keeps', 'done-adhd', 'ahead-mental', 'ophelia-health',
  'findhelp', 'includedhealth', 'lyrahealth',
  'groups-recover', 'ria-health', 'quit-genius', 'workit-health',
  'bicycle-health', 'boulder-care', 'brightview', 'recovery-one',
  'alto-pharmacy', 'capsule-pharmacy', 'truepill', 'nimble-rx',
  'amazon-pharmacy', 'optum-rx', 'express-scripts', 'cvs-health',
  'walgreens', 'rite-aid', 'good-rx', 'blink-health', 'healthwarehouse',
  'pillpack', 'minipharmacy', 'pharmaca', 'wellrx', 'rxless',
  // ── Edtech ────────────────────────────────────────────────────────────────
  'instructure', 'powerschool', 'nwea', 'renaissance', 'newsela',
  'curriculum-associates', 'achieve3000', 'imagine-learning', 'dreambox',
  'prodigy-education', 'khan-academy', 'coursera', 'udemy', 'pluralsight',
  'oreilly', 'linkedin-learning', 'skillshare', 'masterclass', 'brilliant',
  'busuu', 'babbel', 'rosetta-stone', 'pimsleur', 'fluent-u',
  'outschool', 'synthesis', 'primer-edu', 'schoolhouse',
  'girlswhocode',
  'codeacademy', 'codecombat', 'codewars', 'hackerrank',
  'replit', 'codepen', 'glitch', 'stackblitz', 'codesandbox',
  'edx', 'futurelearn', 'udacity-edu', 'epam', 'flatiron-school',
  'coding-dojo', 'general-assembly', 'hack-reactor', 'fullstack',
  'app-academy', 'lambda-school', 'springboard', 'careerfoundry',
  'ironhack', 'le-wagon', 'wild-code-school', 'techlabs',
  // ── Gov / civic tech ─────────────────────────────────────────────────────
  'nava-pbc', 'adhoc-llc', 'fearless-solutions', 'skylight-digital',
  'truss', 'bixal', 'pluribus', 'bah-gov', 'deloitte-digital',
  'accenture-federal', 'leidos', 'saic', 'caci', 'maximus',
  'peraton', 'mantech', 'general-dynamics-it', 'northrop',
  'raytheon', 'l3harris', 'textron', 'huntington-ingalls',
  'bath-iron-works', 'electric-boat', 'newport-news',
  // ── More YC / Startup companies ───────────────────────────────────────────
  'airtable', 'canva', 'deel', 'carta', 'lattice', 'rippling',
  'loom-video', 'notion-labs', 'linear-app', 'mercury-bank',
  'brex-hq', 'ramp-financial', 'pilot-com', 'runway-financial',
  'airbase-hq', 'mainstreet', 'rho-inc', 'found', 'lili-bank',
  'nearside', 'relay', 'novo', 'bluevine', 'kabbage',
  'justworks', 'rippling-hq', 'rippleworks', 'remote-hq',
  'oyster-hr', 'deal', 'remote-year', 'safeguard-global',
  'globalupside', 'globalization-partners', 'papaya-global',
  'immedis', 'activepayroll', 'sky-pay',
  // ── Security / Infra ──────────────────────────────────────────────────────
  'lacework', 'orca-security', 'wiz-io', 'ermetic', 'accurics',
  'aqua-security', 'sysdig', 'twistlock', 'stackrox', 'neuvector',
  'tigera', 'nirmata', 'opscruise', 'appsense',
  'illumio', 'guardicore', 'vectra-ai', 'darktrace', 'extrahop',
  'stamus-networks', 'corelight', 'gigamon', 'netscout',
  'expel', 'huntress', 'cybereason', 'sentinelone',
  'datto', 'kaseya', 'n-able', 'connectwise',
  'liongard', 'auvik', 'pulseway', 'action1',
  'itarian', 'syncro', 'repairshopr', 'atera',
  // ── Data & Analytics ──────────────────────────────────────────────────────
  'dbt-labs', 'airbyte', 'meltano', 'singer-io',
  'stitch-data', 'segment-io', 'rudderstack', 'hightouch-io',
  'census-data', 'grouparoo', 'omnata', 'y42',
  'transform', 'supergrain', 'metriql', 'atlan',
  'alation', 'selectstar', 'amundsen', 'marquez',
  'metaphor-data', 'datahub-project', 'openlineage',
  're-data', 'elementary-data', 'piperider',
  'soda-data', 'great-expectations', 'deequ',
  'datafold-io', 'recce', 'sqlfluff', 'dbt-osmosis',
  // ── Climate & Impact ──────────────────────────────────────────────────────
  'terrawatch', 'carbon-direct', 'planetly', 'ey-parthenon-climate',
  'rubicon-carbon', 'carbonplace', 'thallo', 'flowcarbon',
  'single-use-ain', '11th-hour-project', 'bezos-earth-fund',
  'heirloom-carbon', 'charm-industrial', 'graphyte', 'verdox',
  'origin-materials', '12-trees', 'carbfix', 'climeworks',
  'global-thermostat', 'carbon-engineering', 'octavia-carbon',
  'sustaera', 'noya', 'neto', 'eion', 'lithos-carbon',
  'travertine', 'ebb-carbon', 'planetary-technologies',
  'calcite', 'equatic', 'captura', 'co2-solutions',
  'mangrove-pmx', 'sea6energy', 'running-tide',
  'phykos', 'ocean-based-climate', 'agar',
  // ── Social Impact / Mission ───────────────────────────────────────────────
  'brightline-initiative', 'pathways-to-education',
  'college-possible', 'first-org', 'college-advising-corps',
  'national-college-attainment', 'saga-education',
  'the-knowledge-house', 'puente-project', 'i-mentor',
  'year-up', 'urban-teacher-center', 'teach-for-america',
  'city-year', 'americorps', 'peace-corps',
  'idealab', 'echoing-green', 'ashoka', 'skoll-foundation',
  'omidyar-network', 'schwab-social', 'draper-richards-kaplan',
  'rethink-education', 'owl-ventures', 'learn-capital',
  'reach-capital', 'impact-engine', 'zebras-unite',
  // ── Biotech / Life Sciences ───────────────────────────────────────────────
  'absci', 'arzeda', 'basecamp-research', 'deepmind-bio',
  'envision-genomics', 'era7', 'ge-healthcare', 'genomatica',
  'ginkgo-bioworks', 'grail-bio', 'guardant-health',
  'heliogen', 'inari-agriculture', 'indigo-ag', 'innova-food',
  'joyn-bio', 'khora', 'kymera-therapeutics', 'larimar',
  'light-bio', 'longeviti', 'lumen-bioscience',
  'mango-materials', 'meati-foods', 'menlo-microsystems',
  'metabolon', 'microbiome-labs', 'mirimus', 'modern-biosciences',
  'molecular-data', 'newleaf', 'notch-therapeutics',
  'ohana-biosciences', 'onconova', 'oricell', 'origin-agritech',
  'pattern-bioscience', 'pioneer-square-labs', 'praxis-bio',
  'precision-biosciences', 'prescient-design', 'project-apollo',
  'protomer-technologies', 'proteonics', 'proteovant',
  // ── Batch 4: Games, Space, Deep Tech, E-commerce ─────────────────────────
  'riot-games', 'bungie', 'respawn', 'naughty-dog', 'insomniac',
  'epic-games', 'unity-technologies', 'roblox', 'niantic',
  'kabam', 'jam-city', 'scopely', 'big-fish', 'glu-mobile',
  'zynga', 'playtech', 'evolution-gaming', 'pragmatic-play',
  'netent', 'microgaming', 'yggdrasil', 'push-gaming',
  'planet-labs', 'spire-global', 'hawkeye360', 'iceye',
  'zoox', 'waabi',
  'pixxel', 'satellogic', 'umbra-space', 'capella-space',
  'rocket-lab', 'astra-space', 'relativity-space', 'firefly',
  'ionq', 'rigetti', 'quantinuum', 'xanadu-quantum', 'q-ctrl',
  'boston-dynamics', 'agility-robotics', 'clearpath', 'universal-robots',
  'shopify-dev', 'bigcommerce', 'nacelle', 'fabric-commerce',
  'constructor-io', 'algolia-search', 'coveo', 'bloomreach',
  'bazaarvoice', 'yotpo', 'okendo', 'stamped-io', 'judge-me',
  'attentive-mobile', 'klaviyo-email', 'drip', 'omnisend', 'sendlane',
  'postscript', 'smartrr', 'recharge', 'stay-ai', 'skio',
  'loop-subscriptions', 'ordergroove', 'bold-commerce',
  'rebuy-engine', 'frequently-bought', 'searchpie', 'monk',
  'gorgias-support', 'richpanel', 'gladly-cx', 'tidio-chat',
  'crisp-chat', 'intercom-cx', 'front-cx', 'helpscout-cx',
  'hiver', 'freshdesk-cx', 'zendesk-cx', 're-amaze', 'kustomer-cx',
  // Media & Journalism
  'the-guardian', 'the-intercept', 'propublica', 'vox', 'vox-media',
  'buzzfeed-news', 'huffpost', 'daily-beast', 'vice-media',
  'axios', 'politico', 'the-hill', 'national-journal',
  'the-atlantic', 'new-yorker', 'vanity-fair', 'wired',
  'techcrunch', 'the-verge', 'engadget', 'gizmodo', 'kotaku',
  'ars-technica', 'vice-motherboard', 'mit-technology-review',
  'ieee-spectrum', 'hacker-news', 'slashdot', 'phoronix',
  'anandtech', 'toms-hardware', 'linus-tech', 'digital-trends',
  'cnet', 'pcmag', 'techradar', 'zdnet', 'infoworld',
  'computerworld', 'macworld', 'idownloadblog', '9to5mac',
  // Nonprofits / NGO
  'ford-foundation', 'macarthur-foundation', 'rockefeller-foundation',
  'bill-melinda-gates', 'wellcome-trust', 'wellcome-sanger',
  'chan-zuckerberg', 'bezos-earth', 'bloomberg-philanthropies',
  'hewlett-foundation', 'packard-foundation', 'carnegie-corp',
  'annie-casey', 'robert-wood-johnson', 'kellogg-foundation',
  'lumina-foundation', 'bill-and-melinda', 'simons-foundation',
  'arnold-ventures', 'schmidt-futures', 'open-philanthropy',
  'givewell-org', 'effective-altruism', 'gwwc', 'founders-pledge',
  'giving-what-we-can', 'animal-charity', 'strong-minds',
  'new-incentives', 'evidence-action', 'dispensers-safe-water',
  'charity-water', 'charitywater', 'water-org', 'water-aid', 'lifewater',
  'retro', 'everbridge', 'brightmachines',
];

const DEFAULT_LEVER_CONCURRENCY = 8;

interface LeverPosting {
  text?: string;
  hostedUrl?: string;
  workplaceType?: string;
  categories?: {
    location?: string;
    commitment?: string;
    team?: string;
    department?: string;
  };
  descriptionPlain?: string;
  additionalPlain?: string;
  salaryRange?: { min?: number; max?: number; currency?: string; interval?: string };
  salaryDescriptionPlain?: string;
  createdAt?: number;
}

/**
 * Employer names given in lever.txt (`board|name`), by board name as written. Lever's API never names the
 * company, and a slug like "zerohomes" makes a poor one ("Zerohomes" doesn't match a search for "Zero Homes").
 */
export function leverBoardNames(lines: readonly string[]): Map<string, string> {
  return new Map(lines.filter((line) => line.includes('|') && !line.trim().startsWith('#')).map((line) => {
    const [board, ...name] = line.split('|');
    return [board.trim(), name.join('|').trim()] as [string, string];
  }).filter(([board, name]) => board && name));
}

/**
 * Where a board lives: Lever's EU region keeps its boards on jobs.eu.lever.co and api.eu.lever.co, written `eu:slug` in
 * lever.txt (2026-10-10: IVC Evidensia, SEB, Mobileye...); the rest are on jobs.lever.co.
 */
export function leverBoardHost(board: string): { slug: string; api: string; jobs: string } {
  return board.startsWith('eu:')
    ? { slug: board.slice(3), api: 'https://api.eu.lever.co', jobs: 'https://jobs.eu.lever.co' }
    : { slug: board, api: 'https://api.lever.co', jobs: 'https://jobs.lever.co' };
}

function parseLeverPosting(board: string, posting: LeverPosting, name?: string): NormalizedPortalJob {
  const { slug, jobs } = leverBoardHost(board);
  const location = posting.categories?.location || 'Remote';
  const workplaceType = String(posting.workplaceType ?? '').toLowerCase();
  return {
    title: posting.text || 'Unknown Role',
    // Lever's postings API never includes the company name: the name given in lever.txt, else the board's.
    company: name || prettifyCompanySlug(slug),
    location,
    remote: workplaceType === 'remote' || workplaceType === 'hybrid' || /remote/i.test(location) ? 'Remote' : 'Unknown',
    type: posting.categories?.commitment || 'Full-time',
    sourceUrl: posting.hostedUrl || `${jobs}/${slug}`,
    posted: posting.createdAt ? new Date(posting.createdAt).toISOString() : undefined,
    description: [posting.descriptionPlain, posting.additionalPlain, posting.salaryDescriptionPlain].filter(Boolean).join('\n\n'),
    ...postedSalary(salaryFromRange(posting.salaryRange?.min, posting.salaryRange?.max, posting.salaryRange?.currency, salaryPeriodFromLabel(posting.salaryRange?.interval))),
    tags: posting.categories?.team ? [posting.categories.team] : [],
    meta: [
      ...metaPairs('department', posting.categories?.department ?? ''),
      ...metaPairs('team', posting.categories?.team ?? ''),
      ...metaPairs('employment_type', posting.categories?.commitment ?? ''),
      ...metaPairs('workplace_type', workplaceType),
    ],
  };
}

/** One board's open jobs. */
export async function fetchLeverBoard(board: string, boardName?: string): Promise<NormalizedPortalJob[]> {
  const { slug, api } = leverBoardHost(board);
  const url = `${api}/v0/postings/${encodeURIComponent(slug)}?mode=json`;
  const payload = (await fetchJson(url)) as LeverPosting[];
  return (Array.isArray(payload) ? payload : []).map((job) => parseLeverPosting(board, job, boardName));
}

export async function fetchAllLeverJobs(): Promise<ScrapedJob[]> {
  const envBoards = parseCsvEnv(process.env.LEVER_BOARDS);
  const boards = Array.from(new Set([
    ...(envBoards.length > 0 ? envBoards : DEFAULT_LEVER_BOARDS),
    ...getDiscoveredCompanySlugs('lever'),
  ]));

  const names = leverBoardNames(readPlatformDiscoveryLines('lever'));
  const direct = await scrapeBoards({
    source: 'Lever',
    boards,
    concurrency: Number(process.env.LEVER_CONCURRENCY || DEFAULT_LEVER_CONCURRENCY),
    fetchBoard: (board) => fetchLeverBoard(board, names.get(board)),
  });
  if (scrapedJobCount(direct) > 0) {
    return direct;
  }

  return fetchPortalFallbackJobs('Lever', (url) => /lever\.co/i.test(url));
}
