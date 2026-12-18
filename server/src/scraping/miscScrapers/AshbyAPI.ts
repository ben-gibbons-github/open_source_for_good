import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchPortalJobsFromEndpointList } from '../core/GenericEndpointPortalAPI.js';
import { fetchJson, HttpStatusError, prettifyCompanySlug, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scrapedJobCount } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

const DEFAULT_ASHBY_ORGS = [
  // ── Existing ─────────────────────────────────────────────────────────────
  'openai', 'anthropic', 'stripe', 'notion', 'ramp', 'retool', 'vercel',
  'planetscale', 'chainguard', 'pulley', 'harvey', 'cursor', 'loom',
  'linear', 'vanta', 'fathom', 'mercury', 'perplexityai', 'scaleai',
  'remotecom', 'figma', 'arc', 'posthog', 'chime', 'turing', 'modal',
  'runway', 'character', 'tailscale', 'render', 'warp', 'alan', 'blend360', 'zip',
  // ── AI-native companies (Ashby is popular here) ──────────────────────────
  'mistral', 'cohere', 'together', 'fireworks', 'anyscale', 'replicate',
  'huggingface', 'wandb', 'labelbox', 'snorkel', 'cleanlab',
  'roboflow', 'encord', 'superannotate', 'cvat', 'diffgram',
  'langchain', 'llamaindex', 'weaviate', 'qdrant', 'chroma',
  'deepinfra', 'lepton', 'baseten', 'mystic', 'banana',
  'adept', 'inflection', 'character-ai', 'genesis', 'imbue',
  'lm-sys', 'together-ai', 'fireworks-ai', 'octo-ai', 'perplexity',
  'pika', 'stable-diffusion', 'stability-ai', 'midjourney-labs',
  'elevenlabs', 'resemble', 'coqui', 'tortoise-tts', 'parler',
  'deepgram', 'assemblyai', 'rev-ai', 'speechify', 'krisp',
  'descript', 'cleanvoice', 'podcastle', 'riverside', 'squadcast',
  'jasper', 'writesonic', 'copy-ai', 'rytr', 'hyperwrite',
  'grammarly', 'quillbot', 'wordtune', 'lex-page', 'sudowrite',
  'mem', 'reflect', 'logseq', 'roam', 'obsidian', 'capacities',
  'readwise', 'matter', 'pocket', 'instapaper', 'omnivore',
  'superwhisper', 'otter-ai', 'fireflies', 'avoma', 'fathom-video',
  'granola', 'tldv', 'equal-time', 'jamie', 'meetgeek',
  // ── YC companies (Ashby is very popular with YC) ─────────────────────────
  'airbase', 'airtable', 'akita', 'alertmedia', 'algolia',
  'alltrails', 'alma', 'aloha', 'alphasense', 'altair',
  'altruist', 'amplitude', 'anchor', 'andco', 'anduril',
  'angi', 'antler', 'anvil', 'apexon', 'api3',
  'appcues', 'appfit', 'appian', 'applica', 'apptegy',
  'arden', 'arkive', 'arpa', 'arrakis', 'artemis',
  'astera', 'atmos', 'attio', 'attic', 'atticus',
  'austin', 'authzed', 'autoblocks', 'autofin', 'autokitteh',
  'automated', 'autopilot', 'autoroom', 'autoscout', 'autovol',
  'avela', 'avela-education', 'avertu', 'avion', 'avive',
  'axiom', 'axiomspace', 'axle', 'axon', 'ayasdi',
  'babel-street', 'badgr', 'bageldb', 'bagisto', 'bakkt',
  'balto', 'banana-dev', 'bandcamp', 'bardeen', 'baremetrics',
  'basiq', 'baton', 'bcci', 'beacon', 'beeline',
  'beeper', 'behance', 'bemi', 'bench', 'benchmarks',
  'benchprep', 'bento', 'benzinga', 'bereal', 'betterment',
  'betteryou', 'bigbrain', 'bigleap', 'bigparser', 'bigspring',
  'bildungsraum', 'billie', 'bilt', 'birdeye', 'blackbird',
  'blade', 'blaze', 'bleach', 'blennd', 'blitzy',
  'block', 'blockchair', 'blockdaemon', 'blockset', 'bloomreach',
  'blossom', 'blue', 'blueground', 'bluesky', 'bluestamp',
  'boat', 'boast', 'bokio', 'bolt', 'bookclub',
  'borzo', 'bosta', 'botify', 'brainfood', 'brainly',
  'brainstorm', 'bravado', 'bravo', 'brite', 'brivo',
  'broadn', 'bronco', 'brontobyte', 'broop', 'brownie',
  'bubble', 'built', 'buildkite', 'builtin', 'burro',
  'cabin', 'cake', 'caliper', 'callan', 'callsign',
  'cambly', 'camelot', 'capia', 'captain', 'capvision',
  'carbon', 'cartesi', 'cascade', 'cashapp', 'cashdash',
  'catalyst', 'catalist', 'catchpoint', 'cauliflower',
  'cequence', 'chalk', 'checklyhq', 'checkr', 'chef',
  'chord', 'chroma-labs', 'chrome', 'chronos', 'cicada',
  'cipher', 'ciphr', 'circleback', 'citcon', 'cityblock',
  'civica', 'clairaudience', 'clay', 'clearco', 'clearspend',
  'clerk', 'clickvoyant', 'clinia', 'clipdrop', 'cloudinary',
  'cloudsmith', 'cloudthread', 'cobalt', 'coda', 'codaisseur',
  'codat', 'codefresh', 'codespace', 'coding-ninjas', 'cogito',
  'cognism', 'coherehealth', 'coincept', 'coinswitch', 'colibri',
  'collective', 'colorblind', 'columnapp', 'comake', 'commit',
  'commonplace', 'compact', 'compliant', 'compound', 'confluence',
  'connected', 'conscia', 'contentful', 'contra', 'contxt',
  'convoy', 'cope', 'coral', 'corise', 'corodata',
  'correspondent', 'cortex', 'cosmos', 'cotton', 'craftwork',
  // ── Climate / sustainability ──────────────────────────────────────────────
  'watershed', 'terraformation', 'pachama', 'carbonplan', 'climateai',
  'base-power', 'radiant', 'electronx', 'brimstone', 'twelve',
  'enerparc', 'lightsource', 'greenlight', 'sunrun', 'sunnova',
  'palmetto', 'arcadia', 'octopusenergy', 'gridx', 'volterra',
  'autogrid', 'oracle-utilities', 'itron', 'landis-gyr', 'sensus',
  'uplight', 'bidgee', 'urjanet', 'powerhome', 'suncatcherenergy',
  'powerflex', 'powerledger', 'powerx', 'prescient', 'pridefield',
  'primus', 'proton', 'provectus', 'proxima', 'publicus',
  'purecode', 'putnam', 'pv-magazine', 'qcells', 'qenergy',
  'qlear', 'qros', 'quadient', 'qualytics', 'quanta',
  'quantum-metric', 'quartr', 'quartz', 'qubole', 'quench',
  'queryon', 'quest-analytics', 'questex', 'queue', 'quickbase',
  // ── Healthcare ────────────────────────────────────────────────────────────
  'commure', 'particle', 'athenahealth', 'suki', 'nabla',
  'corti', 'nuance', 'augmedix', 'sopris', 'saykara',
  'healthie', 'elation', 'hint', 'spruce', 'welkin',
  'mary', 'junction', 'aster', 'medallion', 'cartahealthcare',
  'carrot', 'maven', 'progyny', 'kindbody', 'prelude',
  'ivirtu', 'aspire', 'legacy', 'fellow', 'dadi',
  'resolve', 'ovation', 'cofertility', 'conceive',
  'sword', 'kaia', 'hinge', 'nymbl', 'movendo',
  'exer', 'tendo', 'reorg', 'rebalance', 'recover',
  'preferred', 'pear', 'path', 'orexo', 'numinus',
  'mindmaze', 'mindstrong', 'mindpeak', 'mindfull',
  // ── Effective altruism / social impact ───────────────────────────────────
  'givingwhatwecan', 'givewell', 'openphilanthropy', 'lesswrong',
  'malaria-consortium', 'hki-org', 'evidence-action', 'idinsight',
  'innovations-poverty-action', 'poverty-action-lab',
  'strikingly', 'strongdm', 'subnet', 'subsplash', 'substance',
  'subtask', 'sudowrite', 'sugarcrm', 'suite', 'sumerian',
  'summit', 'supabase', 'supercritical', 'supergood', 'superman',
  'superset', 'suprawatch', 'suprnation', 'supy', 'surge',
  'surgio', 'swiftly', 'swiggy', 'swile', 'switchboard',
  'switchup', 'synack', 'synaptic', 'synbiotic', 'synctera',
  'syndio', 'synqq', 'sysdig', 'systemic', 'tableau',
  // ── More AI-native / LLM tooling ─────────────────────────────────────────
  'dust-tt', 'fixie-ai', 'gptify', 'humanloop', 'promptlayer',
  'langfuse', 'helicone', 'brainlid', 'traceloop', 'phoenix-arize',
  'ragas', 'prompttools', 'chainlit', 'streamlit-llm',
  'vectara', 'zilliz', 'turbopuffer', 'activeloop', 'lancedb',
  'marqo', 'meilisearch', 'algolia', 'typesense', 'elasticsearch',
  'opensearch', 'weaviate-cloud', 'qdrant-cloud', 'chroma-db',
  'pinecone-io', 'faiss-meta', 'annoy', 'hnswlib',
  'gpt4all', 'koboldai', 'text-generation-ui', 'oobabooga',
  'private-gpt', 'localai', 'ollama', 'jan-io', 'lmstudio',
  'openrouter', 'poe-quora', 'forefront', 'nat-dev',
  // ── Developer Tools / IDE ─────────────────────────────────────────────────
  'jetbrains', 'zed-dev', 'nova-editor', 'sublime-text',
  'vim-neovim', 'emacs', 'helix-editor', 'lapce', 'xi-editor',
  'codium-ai', 'tabnine', 'codeium', 'supermaven',
  'sapling-vcs', 'jujutsu-vcs', 'fossil-scm', 'mercurial-scm',
  'gitbutler', 'gitpod', 'github-codespaces', 'devcontainer',
  'nix-flakes', 'home-manager', 'nixpkgs', 'flox-dev',
  'devbox', 'devenv', 'mise-cli', 'asdf-vm', 'rtx-dev',
  'proto-dev', 'homebrew', 'scoop', 'chocolatey', 'winget',
  // ── Infra / Platform tools ────────────────────────────────────────────────
  'flagger', 'argo-cd', 'flux-cd', 'spinnaker', 'harness',
  'waypoint', 'nomad', 'consul', 'vault-hashicorp', 'boundary',
  'atlantis', 'env0', 'spacelift', 'scalr', 'terrateam',
  'opentofu', 'gruntwork', 'terragrunt', 'terraspace',
  'pulumi-cloud', 'crossplane-io', 'porter-dev', 'qovery-io',
  'coolify-io', 'dokploy', 'caprover', 'easypanel',
  'portainer', 'rancher', 'lens-io', 'k9s', 'k3s',
  'microk8s', 'kind-k8s', 'minikube', 'colima', 'lima-vm',
  // ── Web3 / Crypto ─────────────────────────────────────────────────────────
  'alchemy-web3', 'infura-eth', 'moralis-web3', 'thirdweb',
  'quicknode', 'ankr', 'chainstack', 'getblock',
  'blocknative', 'tenderly', 'defender-openzeppelin',
  'hardhat', 'foundry-rs', 'truffle', 'brownie-eth',
  'dapptools', 'scaffold-eth', 'create-eth-app',
  'rainbow-me', 'zerion', 'debank', 'zapper-fi',
  'rotki', 'tax-bit', 'cointracker', 'koinly',
  // ── Education Technology ───────────────────────────────────────────────────
  'pear-deck', 'nearpod', 'classcraft', 'kahoot-edu',
  'quizlet', 'brainscape', 'anki-decks', 'mochi-cards',
  'remnote', 'roam-research', 'obsidian-md', 'logseq-app',
  'notion-edu', 'craft-docs', 'anytype', 'appflowy',
  'capacities-so', 'heptabase', 'tana-inc',
  // ── Climate & Clean Energy ────────────────────────────────────────────────
  'amp-robotics', 'amp-energy', 'ample-ev', 'ampUp',
  'electric-era', 'ev-connect', 'evgateway', 'greenlots',
  'chargepoint-ev', 'blink-charging', 'volta-charging',
  'sema-connect', 'powerflex-ev', 'fp-ev', 'lectron',
  'lectrium', 'emporia-energy', 'sense-home', 'ohm-connect',
  'arcadia-power', 'clean-choice', 'community-energy',
  'green-mountain-power', 'comed', 'pge-careers',
  // ── Health / Wellness tech ────────────────────────────────────────────────
  'headspace-health', 'calm-app', 'peloton-health',
  'whoop-inc', 'oura-ring', 'eight-sleep', 'purple-mattress',
  'casper-sleep', 'tuft-needle', 'saatva', 'helix-sleep',
  'native-deodorant', 'act-plus-acre', 'ritual-vitamins',
  'care-of-vitamins', 'hims-health', 'keeps-health', 'ro-health',
  'nurx', 'wisp', 'maven-clinic', 'progyny-inc',
  'natera-health', 'color-health', 'recombine', 'ovie',
  // ── Remote Work / Future of Work ─────────────────────────────────────────
  'loom-com', 'mmhmm', 'toucan-work', 'miro-board',
  'gather-town', 'teamflow', 'sococo', 'gatheround',
  'butter-us', 'mentimeter', 'slido', 'kahoot-work',
  'klaxoon', 'conceptboard', 'mural-co', 'figma-collab',
  'miro-async', 'loom-async', 'clay-async', 'rewatch',
  'grain-video', 'fireflies-ai', 'otter-ai', 'avoma-ai',
  'fathom-video', 'meetgeek', 'equal-time', 'granola-hq',
];
const DEFAULT_ASHBY_MAX_CONCURRENCY = 12;

function findJobArrays(value: unknown): Array<Array<Record<string, unknown>>> {
  if (Array.isArray(value)) {
    const maybeJobArray = value.every(
      (entry) => typeof entry === 'object' && entry !== null && ('id' in entry || 'title' in entry),
    );
    if (maybeJobArray) {
      return [value as Array<Record<string, unknown>>];
    }

    return value.flatMap((entry) => findJobArrays(entry));
  }

  if (!value || typeof value !== 'object') {
    return [];
  }

  return Object.values(value).flatMap((entry) => findJobArrays(entry));
}

function parseAshbyEmbeddedData(org: string, html: string, company: string): NormalizedPortalJob[] {
  const match = html.match(/window\.__appData\s*=\s*(\{[\s\S]*?\});/);
  if (!match) {
    return [];
  }

  try {
    const payload = JSON.parse(match[1]);
    const arrays = findJobArrays(payload);
    const normalized: NormalizedPortalJob[] = [];

    for (const arr of arrays) {
      for (const job of arr) {
        const id = typeof job.id === 'string' ? job.id : '';
        const title = typeof job.title === 'string' ? job.title.trim() : '';
        const location = typeof job.locationName === 'string' ? job.locationName : 'Remote';
        const type = typeof job.employmentType === 'string' ? job.employmentType : 'Full-time';
        const department = typeof job.departmentName === 'string' ? job.departmentName : '';

        if (!id || !title) {
          continue;
        }

        normalized.push({
          title,
          company,
          location,
          remote: /remote/i.test(location) ? 'Remote' : 'Unknown',
          type,
          sourceUrl: `https://jobs.ashbyhq.com/${org}/job/${id}`,
          description: '',
          tags: ['Ashby', ...(department ? [department] : [])],
        });
      }
    }

    const dedup = new Map<string, NormalizedPortalJob>();
    for (const row of normalized) {
      dedup.set(row.sourceUrl, row);
    }
    return Array.from(dedup.values());
  } catch {
    return [];
  }
}

function formatAshbyCompensation(value: unknown): string {
  if (!value || typeof value !== 'object') {
    return '';
  }

  const compensation = value as Record<string, unknown>;
  const parts = [
    compensation.currency,
    compensation.minValue ?? compensation.min,
    compensation.maxValue ?? compensation.max,
    compensation.interval,
  ].map((part) => String(part ?? '').trim()).filter(Boolean);
  return parts.length > 0 ? `Compensation: ${parts.join(' ')}` : 'Compensation included.';
}

interface AshbyCompensationComponent {
  compensationType?: string;
  interval?: string;
  currencyCode?: string | null;
  minValue?: number | null;
  maxValue?: number | null;
}

/** The salary component of a posting's compensation, and what else it offers (equity, commission, bonus). */
function ashbyCompensation(value: unknown): { salary: ReturnType<typeof salaryFromRange>; offers: string[] } {
  const compensation = (value && typeof value === 'object' ? value : {}) as { summaryComponents?: AshbyCompensationComponent[] };
  const components = Array.isArray(compensation.summaryComponents) ? compensation.summaryComponents : [];
  const pay = components.find((component) => /salary|hourly/i.test(String(component.compensationType ?? '')) && (component.minValue || component.maxValue));
  const salary = pay ? salaryFromRange(pay.minValue, pay.maxValue, pay.currencyCode, salaryPeriodFromLabel(pay.interval)) : null;
  const offers = components
    .map((component) => String(component.compensationType ?? ''))
    .filter((type) => type && !/salary|hourly/i.test(type))
    .map((type) => `offers ${type.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase().replace(/ percentage$/, '')}`);
  return { salary, offers: Array.from(new Set(offers)) };
}

// Ashby's postings API never names the company: the name given in ashby.txt (the board page's own), else the board's.
export async function fetchAshbyOrgJobs(org: string, name?: string): Promise<NormalizedPortalJob[]> {
  const company = name || prettifyCompanySlug(org);
  let payload: { jobs?: Array<Record<string, unknown>> };
  try {
    payload = await fetchJson(
      `https://api.ashbyhq.com/posting-api/job-board/${encodeURIComponent(org)}?includeCompensation=true`,
    ) as { jobs?: Array<Record<string, unknown>> };
  } catch (error) {
    // A 404 means the board doesn't exist, so the HTML page won't either.
    if (error instanceof HttpStatusError && error.status === 404) {
      throw error;
    }
    const response = await scraperFetch(`https://jobs.ashbyhq.com/${org}`, {
      method: 'GET', signal: AbortSignal.timeout(30_000), headers: { Accept: 'text/html,application/xhtml+xml' },
    });
    return response.ok ? parseAshbyEmbeddedData(org, await response.text(), company) : [];
  }

  const jobs = Array.isArray(payload.jobs) ? payload.jobs : [];
  return jobs.flatMap((job) => {
    const id = String(job.id ?? '').trim();
    const title = String(job.title ?? '').trim();
    if (!id || !title || job.isListed === false) return [];
    const location = String(job.locationName ?? job.location ?? 'Unknown').trim() || 'Unknown';
    const department = String(job.departmentName ?? job.department ?? '').trim();
    const compensation = formatAshbyCompensation(job.compensation);
    const pay = ashbyCompensation(job.compensation);
    const workplaceType = String(job.workplaceType ?? '').toLowerCase();
    return [{
      title,
      company,
      location,
      remote: job.isRemote === true || workplaceType === 'remote' || workplaceType === 'hybrid' || /remote/i.test(location) ? 'Remote' : 'Unknown',
      type: String(job.employmentType ?? 'Unknown'),
      sourceUrl: String(job.applyUrl ?? `https://jobs.ashbyhq.com/${org}/job/${id}`),
      posted: typeof job.publishedAt === 'string' ? job.publishedAt : undefined,
      description: [compensation, String(job.descriptionPlain ?? job.descriptionHtml ?? '')].filter(Boolean).join('\n\n'),
      tags: ['Ashby', department, compensation].filter(Boolean),
      ...postedSalary(pay.salary),
      meta: [
        ...metaPairs('department', department),
        ...metaPairs('team', typeof job.team === 'string' && job.team !== department ? job.team : ''),
        ...metaPairs('employment_type', String(job.employmentType ?? '').replace(/([a-z])([A-Z])/g, '$1-$2').toLowerCase()),
        ...metaPairs('workplace_type', String(job.workplaceType ?? '').replace(/([a-z])([A-Z])/g, '$1-$2').toLowerCase()),
        ...pay.offers,
      ],
    }];
  });
}

export async function fetchAllAshbyJobs(): Promise<ScrapedJob[]> {
  const direct = await fetchPortalJobsFromEndpointList({
    source: 'Ashby',
    envVar: 'ASHBY_FEED_ENDPOINTS',
  });

  if (direct.length > 0) {
    return direct;
  }

  const envOrgs = (process.env.ASHBY_ORGS || '')
    .split(',')
    .map((value) => value.trim())
    .filter(Boolean);
  const orgs = Array.from(new Set([
    ...(envOrgs.length > 0 ? envOrgs : DEFAULT_ASHBY_ORGS),
    ...getDiscoveredCompanySlugs('ashby'),
  ]));

  const names = getDiscoveredBoardNames('ashby');
  const jobs = await scrapeBoards({
    source: 'Ashby',
    boards: orgs,
    concurrency: Number(process.env.ASHBY_MAX_CONCURRENCY || DEFAULT_ASHBY_MAX_CONCURRENCY),
    fetchBoard: (org) => fetchAshbyOrgJobs(org, names.get(org)),
  });
  if (scrapedJobCount(jobs) > 0) {
    return jobs;
  }

  return fetchPortalFallbackJobs('Ashby', (url) => /ashbyhq\.com/i.test(url));
}
