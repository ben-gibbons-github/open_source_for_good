// Where each job came from, as job tiles and the Sources page credit it. Several sources license
// their listings on condition that we name them and link back (their terms are linked below); jobs
// from employers' own career sites credit the employer's site. Keyed by scraper component name, which
// is what a job's `source` holds. The server's SourceCompliance.ts lists the sources we don't use.

export interface SourceCredit {
  /** Short name shown on job tiles ("via EURES"). */
  label: string
  /** The source's own site. */
  homeUrl: string
  /** The credit its terms ask for, shown on the Sources page. */
  credit: string
  /** Its terms, licence or API docs. */
  termsUrl?: string
  kind: 'government' | 'partner'
  /** Tile wording when the source asks for a fixed phrase (Adzuna: "Jobs by Adzuna"). */
  tileText?: string
}

const REMOTE_OK: SourceCredit = {
  label: 'Remote OK',
  homeUrl: 'https://remoteok.com',
  credit: 'Remote jobs from Remote OK, linked back to each listing on remoteok.com.',
  termsUrl: 'https://remoteok.com/api',
  kind: 'partner',
}

export const SOURCE_CREDITS: Record<string, SourceCredit> = {
  EURES: {
    label: 'EURES',
    homeUrl: 'https://eures.europa.eu',
    credit: 'Job vacancies from EURES, the European Job Mobility Portal. © European Labour Authority; reuse is authorised provided the source is acknowledged.',
    termsUrl: 'https://eures.europa.eu/legal-notice_en',
    kind: 'government',
  },
  HelloWork: {
    label: 'Hello Work',
    homeUrl: 'https://www.hellowork.mhlw.go.jp/',
    credit: 'ハローワークインターネットサービスからの転載 — job information reposted from the Hello Work Internet Service (Ministry of Health, Labour and Welfare, Japan). Maps and images are not reposted, and withdrawn postings are removed.',
    termsUrl: 'https://www.hellowork.mhlw.go.jp/info/sitepolicy.html',
    kind: 'government',
  },
  Platsbanken: {
    label: 'Platsbanken',
    homeUrl: 'https://arbetsformedlingen.se/platsbanken/',
    credit: 'Job ads from Platsbanken (Arbetsförmedlingen, the Swedish Public Employment Service) via the JobTech Dev open data API.',
    termsUrl: 'https://jobtechdev.se/',
    kind: 'government',
  },
  TaiwanJobs: {
    label: 'Taiwan Jobs',
    homeUrl: 'https://www.taiwanjobs.gov.tw/',
    credit: '台灣就業通 (Taiwan Jobs), Workforce Development Agency, Ministry of Labor: government open data under the Open Government Data License, version 1.0.',
    termsUrl: 'https://data.gov.tw/license',
    kind: 'government',
  },
  TeachingVacancies: {
    label: 'Teaching Vacancies',
    homeUrl: 'https://teaching-vacancies.service.gov.uk/',
    credit: "Teaching Vacancies, the Department for Education's service. Contains public sector information licensed under the Open Government Licence v3.0.",
    termsUrl: 'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/',
    kind: 'government',
  },
  USAJobs: {
    label: 'USAJOBS',
    homeUrl: 'https://www.usajobs.gov/',
    credit: "USAJOBS, the U.S. federal government's official employment site, through its public API.",
    termsUrl: 'https://developer.usajobs.gov/',
    kind: 'government',
  },
  FranceTravail: {
    label: 'France Travail',
    homeUrl: 'https://www.francetravail.fr/',
    credit: "Job offers from France Travail, France's public employment service, through its official API.",
    termsUrl: 'https://francetravail.io/',
    kind: 'government',
  },
  NAV: {
    label: 'NAV',
    homeUrl: 'https://arbeidsplassen.nav.no/',
    credit: "Job ads from arbeidsplassen.no, the job database of NAV (the Norwegian Labour and Welfare Administration), through NAV's job vacancy API. Ads NAV closes are taken down as soon as its feed shows it.",
    termsUrl: 'https://arbeidsplassen.nav.no/vilkar-api',
    kind: 'government',
  },
  NYCCityJobs: {
    label: 'NYC Jobs',
    homeUrl: 'https://cityjobs.nyc.gov/',
    credit: "City of New York job postings from NYC Jobs (cityjobs.nyc.gov), the City's official jobs site, run by the Department of Citywide Administrative Services.",
    termsUrl: 'https://www.nyc.gov/main/terms-of-use',
    kind: 'government',
  },
  NYSStateJobs: {
    label: 'StateJobsNY',
    homeUrl: 'https://statejobs.ny.gov/',
    credit: "New York State job vacancies from StateJobsNY (statejobs.ny.gov), the State's official jobs site, run by the Department of Civil Service.",
    kind: 'government',
  },
  CalCareers: {
    label: 'CalCareers',
    homeUrl: 'https://www.calcareers.ca.gov/',
    credit: 'State of California job postings from CalCareers (CalHR).',
    termsUrl: 'https://www.calhr.ca.gov/conditions-of-use',
    kind: 'government',
  },
  EdJoin: {
    label: 'EdJoin',
    homeUrl: 'https://www.edjoin.org/',
    credit: "California school district jobs from EdJoin (San Joaquin County Office of Education).",
    kind: 'government',
  },
  ChileBNE: {
    label: 'Bolsa Nacional de Empleo',
    homeUrl: 'https://www.bne.cl/',
    credit: "Chile's Bolsa Nacional de Empleo (Ministry of Labour and Social Security): its own offers and public-sector offers.",
    kind: 'government',
  },
  Jooble: {
    label: 'Jooble',
    homeUrl: 'https://jooble.org/',
    credit: 'Listings from the Jooble partner API.',
    termsUrl: 'https://jooble.org/api/about',
    kind: 'partner',
  },
  JoobleV2: {
    label: 'Jooble',
    homeUrl: 'https://jooble.org/',
    credit: 'Listings from the Jooble partner API.',
    termsUrl: 'https://jooble.org/api/about',
    kind: 'partner',
  },
  Adzuna: {
    label: 'Adzuna',
    homeUrl: 'https://www.adzuna.co.uk/',
    credit: 'Jobs by Adzuna, from the Adzuna API.',
    termsUrl: 'https://developer.adzuna.com/docs/terms_of_service',
    kind: 'partner',
    tileText: 'Jobs by Adzuna',
  },
  Reed: {
    label: 'Reed',
    homeUrl: 'https://www.reed.co.uk/',
    credit: 'UK jobs from the reed.co.uk Jobseeker API.',
    termsUrl: 'https://www.reed.co.uk/developers/jobseeker',
    kind: 'partner',
  },
  Himalayas: {
    label: 'Himalayas',
    homeUrl: 'https://himalayas.app/',
    credit: 'Remote jobs from the Himalayas API, linked back to each listing on himalayas.app.',
    termsUrl: 'https://himalayas.app/api',
    kind: 'partner',
  },
  Remotive: {
    label: 'Remotive',
    homeUrl: 'https://remotive.com/',
    credit: 'Remote jobs from the Remotive API, linked back to each listing on remotive.com.',
    termsUrl: 'https://github.com/remotive-io/remote-jobs-api',
    kind: 'partner',
  },
  JobicyRSS: {
    label: 'Jobicy',
    homeUrl: 'https://jobicy.com/',
    credit: 'Remote jobs from the Jobicy feed; Jobicy is the original source of each listing.',
    termsUrl: 'https://jobicy.com/jobs-rss-feed',
    kind: 'partner',
  },
  ArbeitNow: {
    label: 'Arbeitnow',
    homeUrl: 'https://www.arbeitnow.com/',
    credit: 'Jobs from the Arbeitnow API.',
    termsUrl: 'https://www.arbeitnow.com/api',
    kind: 'partner',
  },
  GetOnBoard: {
    label: 'Get on Board',
    homeUrl: 'https://www.getonbrd.com/',
    credit: 'Latin American tech jobs from the Get on Board API.',
    termsUrl: 'https://www.getonbrd.com/api-docs',
    kind: 'partner',
  },
  HackerNewsWhoIsHiring: {
    label: 'Hacker News',
    homeUrl: 'https://news.ycombinator.com/',
    credit: 'Posts from the monthly Hacker News "Who is hiring?" threads, via the Hacker News API.',
    termsUrl: 'https://github.com/HackerNews/API',
    kind: 'partner',
  },
  RemoteOK: REMOTE_OK,
}

// The Remote OK category scrapers (RemoteOKDeveloper, RemoteOKSales, ...) share its credit.
function lookup(source: string): SourceCredit | undefined {
  return SOURCE_CREDITS[source] ?? (source.startsWith('RemoteOK') ? REMOTE_OK : undefined)
}

function sameSite(url: string, homeUrl: string): boolean {
  try {
    const domain = (value: string) => new URL(value).hostname.replace(/^www\./, '').split('.').slice(-2).join('.')
    return domain(url) === domain(homeUrl)
  } catch {
    return false
  }
}

/**
 * What a job tile shows next to its date: the source that gave us the job, linking to the job on
 * that source's site (or to the site itself). Jobs from employers' career sites link to the posting.
 */
export function sourceCreditForJob(source: string | undefined, sourceUrl: string | undefined): { text: string; href: string; title: string } | null {
  const credit = source ? lookup(source) : undefined
  const url = String(sourceUrl ?? '').trim()
  if (credit) {
    const href = url && sameSite(url, credit.homeUrl) ? url : credit.homeUrl
    return { text: credit.tileText ?? `via ${credit.label}`, href, title: credit.credit }
  }
  if (!url) return null
  return { text: 'Employer site', href: url, title: "This job comes from the employer's own careers site." }
}

export const EMPLOYER_PLATFORMS = [
  'Workday', 'Oracle Recruiting', 'SAP SuccessFactors', 'Taleo', 'iCIMS', 'Greenhouse', 'Lever', 'Ashby', 'Workable', 'Paylocity',
  'ADP', 'Breezy HR', 'Recruitee', 'Personio', 'Teamtailor', 'Phenom', 'Eightfold', 'Avature', 'Jobvite',
  'PageUp', 'BrassRing', 'Cornerstone', 'JazzHR', 'CareerPlug', 'ApplicantPro', 'symplr', 'HealthcareSource', 'AppliTrack', 'Pinpoint',
  'GreetingHR', 'HRMDirect', 'Freshteam', 'Radancy', 'HiringThing', 'softgarden',
]
