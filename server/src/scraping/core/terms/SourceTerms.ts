import type { TermsExtract } from './TermsDocuments.js';

// Every source's terms of use, and what we found when we read them. Snapshots of each document's
// text live in server/terms/ (npm run terms:update writes them); `npm run terms:check` downloads the
// documents again and fails when one has changed, so we re-read it before relying on it.
//
// Whether a source may be used at all is decided in ../SourceCompliance.ts (BLOCKED_SOURCES,
// PAUSED_SOURCES); this file records the evidence. See ScrapingPolicy.md.

export const TERMS_REVIEWED_ON = '2026-09-28';

export interface TermsDocument {
  url: string;
  title: string;
  /** How to read the page (default: an HTML page). */
  extract?: TermsExtract;
  /** The site turns our crawler away (bot wall or robots.txt): read the Internet Archive's latest copy. */
  viaArchive?: boolean;
  /** Can't be checked automatically (the text only renders in a browser); read it by hand. */
  manualReason?: string;
}

export interface SourceTermsReview {
  documents: string[];
  /** What the documents say about our use, with the clause that decides it. */
  finding: string;
  /** What we keep doing to stay within the terms. */
  conditions?: string[];
  /** The source publishes no terms we could find. */
  noTermsFound?: boolean;
}

const RENDERED_BY_SCRIPT = 'the text only renders in a browser';

export const TERMS_DOCUMENTS: Record<string, TermsDocument> = {
  // Employer career-site platforms (ATS).
  'greenhouse-job-board-api': { url: 'https://docs.greenhouse.io/job-board.html', title: 'Greenhouse Job Board API' },
  'greenhouse-legal': { url: 'https://www.greenhouse.com/legal', title: 'Greenhouse legal documents' },
  'lever-postings-api': { url: 'https://raw.githubusercontent.com/lever/postings-api/master/README.md', title: 'Lever Postings API', extract: 'text' },
  'lever-terms': { url: 'https://www.lever.co/legal/terms-of-service', title: 'Lever Terms of Service' },
  'ashby-posting-api': { url: 'https://developers.ashbyhq.com/docs/public-job-posting-api', title: 'Ashby Job Postings API' },
  'ashby-terms': { url: 'https://www.ashbyhq.com/resources/terms', title: 'Ashby Terms of Service' },
  'workable-terms': { url: 'https://www.workable.com/terms', title: 'Workable Terms of Service' },
  'bamboohr-terms': { url: 'https://www.bamboohr.com/legal/terms-of-service', title: 'BambooHR Terms of Service' },
  'breezy-terms': { url: 'https://breezy.hr/policies/terms', title: 'Breezy HR Terms of Service', manualReason: 'breezy.hr turns our crawler away (403) and the Internet Archive has no copy' },
  'recruitee-terms': { url: 'https://recruitee.com/terms', title: 'Recruitee (Tellent) Terms' },
  'personio-terms': { url: 'https://www.personio.com/terms/', title: 'Personio General Terms & Conditions', viaArchive: true },
  'personio-xml-feed': { url: 'https://support.personio.de/hc/en-us/articles/207576365-Integrate-jobs-from-Personio-into-your-website-via-XML', title: 'Personio: publishing jobs via the XML feed' },
  'teamtailor-terms': { url: 'https://www.teamtailor.com/en/terms-and-conditions/', title: 'Teamtailor Terms and Conditions' },
  'rippling-terms': { url: 'https://static-assets.ripplingcdn.com/legal/en-US/user_terms_of_service.html', title: 'Rippling User Terms of Service (linked from job boards as app.rippling.com/legal/user)' },
  'smartrecruiters-candidate-terms': { url: 'https://www.smartrecruiters.com/legal/terms-of-use/', title: 'SmartRecruiters Candidate Terms of Use' },
  'workday-site-terms': { url: 'https://www.workday.com/en-us/legal/site-terms.html', title: 'Workday Website Terms' },
  'oracle-terms': { url: 'https://www.oracle.com/legal/terms/', title: 'Oracle Terms of Use', viaArchive: true },
  'sap-terms': { url: 'https://www.sap.com/about/legal/terms-of-use.html', title: 'Terms of Use for SAP Websites', viaArchive: true },
  'phenom-terms': { url: 'https://www.phenom.com/terms--conditions', title: 'Phenom Terms and Conditions' },
  'eightfold-aup': { url: 'https://eightfold.ai/acceptable-use-policy/', title: 'Eightfold Acceptable Use Policy' },
  'icims-terms': { url: 'https://www.icims.com/legal/terms-of-use/', title: 'iCIMS Terms of Use' },
  'jobvite-terms': { url: 'https://www.jobvite.com/terms-of-use/', title: 'Jobvite Terms of Use' },
  'paylocity-api-terms': { url: 'https://www.paylocity.com/terms-and-conditions/', title: 'Paylocity API and service terms', viaArchive: true },
  'adp-legal': { url: 'https://www.adp.com/legal.aspx', title: 'ADP Terms and Conditions' },
  'cornerstone-terms': { url: 'https://www.cornerstoneondemand.com/terms-of-use/', title: 'Cornerstone OnDemand Terms of Use' },
  'jazzhr-terms': { url: 'https://www.jazzhr.com/terms-of-service', title: 'JazzHR Terms of Service' },
  'careerplug-user-terms': { url: 'https://www.careerplug.com/user-terms-of-service/', title: 'CareerPlug User Terms of Service' },
  'hireology-terms': { url: 'https://www.hireology.com/terms', title: 'Hireology Terms of Use' },
  'isolved-ta-terms': { url: 'https://www.applicantpro.com/terms', title: 'isolved Talent Acquisition (ApplicantPro) Terms of Service' },
  'avature-terms': { url: 'https://www.avature.net/terms-of-use/', title: 'Avature Terms of Use' },
  'clearcompany-terms': { url: 'https://clearcompany.com/terms-conditions', title: "ClearCompany's subscription agreement (terms-conditions), the terms of HRMDirect's owner" },
  'swipeclock-terms': { url: 'https://www3.swipeclock.com/terms-of-use/', title: "Swipeclock Terms of Use (ApplicantStack's owner)" },
  'homerun-terms': { url: 'https://www.homerun.co/terms-of-service', title: 'Homerun Terms of Service' },
  'hiringthing-terms': { url: 'https://hiringthing.com/terms-of-use', title: 'HiringThing Terms of Service', viaArchive: true },
  'softgarden-terms': { url: 'https://softgarden.com/en/terms/', title: 'softgarden Terms of Use' },
  'softgarden-legal': { url: 'https://softgarden.com/en/legal/', title: 'softgarden Legal notice' },
  'freshworks-terms': { url: 'https://www.freshworks.com/terms/', title: 'Freshworks Terms of Service (Freshteam is a Freshworks product)' },
  'greetinghr-user-policy': { url: 'https://www.greetinghr.com/terms/user_policy', title: 'GreetingHR terms of use for corporate members (기업회원 통합 이용약관)' },
  'pinpoint-aup': { url: 'https://www.pinpointhq.com/security-privacy/acceptable-use-policy', title: 'Pinpoint Acceptable Use Policy', viaArchive: true },
  'symplr-legal': { url: 'https://www.symplr.com/privacy-policy', title: 'symplr Legal and Privacy' },
  'frontline-privacy': { url: 'https://www.frontlineeducation.com/pages/privacy-policy/', title: 'Frontline Education Privacy Policy (its only legal page; no terms of use)' },

  // Public employment services and open data.
  'eures-legal': { url: 'https://eures.europa.eu/eures-legal-notice_en', title: 'EURES legal notice' },
  'hellowork-sitepolicy': { url: 'https://www.hellowork.mhlw.go.jp/info/sitepolicy.html', title: 'Hello Work Internet Service site policy (reposting rules)' },
  'jobtech-openapi': { url: 'https://jobsearch.api.jobtechdev.se/swagger.json', title: 'JobTech JobSearch API (licence)', extract: 'openapi-info' },
  'taiwan-dataset': { url: 'https://data.gov.tw/api/v2/rest/dataset/44062', title: 'Taiwan Jobs job list dataset (licence 1 = Open Government Data License v1.0)', extract: 'datagovtw-dataset' },
  'taiwan-ogdl': { url: 'https://data.gov.tw/license', title: 'Open Government Data License, version 1.0' },
  'teachingvacancies-terms': { url: 'https://teaching-vacancies.service.gov.uk/pages/terms-and-conditions', title: 'Teaching Vacancies terms and conditions' },
  'ogl-v3': { url: 'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/', title: 'Open Government Licence v3.0' },
  'nyc-terms-of-use': { url: 'https://www.nyc.gov/main/terms-of-use', title: 'NYC.gov Terms of Use (linked from cityjobs.nyc.gov job pages)' },
  'calhr-conditions': { url: 'https://www.calhr.ca.gov/conditions-of-use/', title: 'CalHR conditions of use' },
  'usajobs-terms-of-use': { url: 'https://developer.usajobs.gov/guides/terms-of-use', title: 'USAJOBS developer site terms of use' },
  'usajobs-api-terms': { url: 'https://developer.usajobs.gov/', title: 'USAJOBS API terms of service', manualReason: `${RENDERED_BY_SCRIPT}; accepted when requesting an API key` },
  'francetravail-cgu': { url: 'https://www.francetravail.fr/informations/informations-legales-et-conditio/conditions-generales-dutilisatio.html', title: "France Travail conditions générales d'utilisation" },
  'francetravail-licence': { url: 'https://francetravail.io/data/documentation/licences-reutilisation/licence-offres-emploi', title: 'France Travail job-offer reuse licence', manualReason: RENDERED_BY_SCRIPT },
  'nav-api-terms': { url: 'https://arbeidsplassen.nav.no/vilkar-api', title: 'NAV terms for the job ad API (Vilkår for bruk av API for stillingsannonsar)' },
  'nav-feed-docs': { url: 'https://navikt.github.io/pam-stilling-feed/', title: 'NAV Job Vacancy Feed documentation' },
  'nav-site-terms': { url: 'https://arbeidsplassen.nav.no/vilkar-og-retningslinjer', title: 'arbeidsplassen.no terms and guidelines' },
  // CareerOneStop's site turns our crawler away (403), so these are read from the Internet Archive.
  'careeronestop-licence': { url: 'https://www.careeronestop.org/Developers/WebAPI/registration.aspx', title: 'CareerOneStop Data Sharing and Use/Display Click License Agreement', extract: 'aspnet-html', viaArchive: true },
  'careeronestop-jobs-api': { url: 'https://www.careeronestop.org/Developers/WebAPI/jobs-api-updates.aspx', title: 'CareerOneStop Jobs API updates (access approved by NLx)', extract: 'aspnet-html', viaArchive: true },
  'careeronestop-job-details-api': { url: 'https://www.careeronestop.org/Developers/WebAPI/Jobs/get-jobs-byid-v2.aspx', title: 'CareerOneStop Get Job by ID API V2 (suggested citation)', extract: 'aspnet-html', viaArchive: true },
  'nlx-data-request': { url: 'https://nlxresearchhub.org/request-nlx-data', title: 'NLx Research Hub: requesting NLx data' },
  'cbop-conditions': { url: 'https://api.dane.gov.pl/media/resources/20211109/warunki_udostepniania_ofert_cbop.docx', title: 'Poland: conditions for sharing job offers from the Central Job Offers Database (CBOP)', manualReason: 'a Word document; its text is kept in terms/manual/cbop-conditions.txt' },

  // Job boards and aggregators that offer their listings for reuse.
  'adzuna-api-terms': { url: 'https://developer.adzuna.com/docs/terms_of_service', title: 'Adzuna API terms of service' },
  'jooble-api': { url: 'https://jooble.org/api/about', title: 'Jooble REST API', viaArchive: true },
  'jooble-terms': { url: 'https://jooble.org/info/terms', title: 'Jooble Terms of Service', viaArchive: true },
  'reed-jobseeker-api': { url: 'https://www.reed.co.uk/developers/jobseeker', title: 'Reed Jobseeker API' },
  'reed-policies': { url: 'https://www.reed.co.uk/policies', title: 'Reed policies and terms' },
  'himalayas-api': { url: 'https://himalayas.app/api', title: 'Himalayas API' },
  'himalayas-terms': { url: 'https://himalayas.app/terms', title: 'Himalayas Terms' },
  'github-api-terms': { url: 'https://docs.github.com/en/site-policy/github-terms/github-terms-of-service', title: 'GitHub Terms of Service (API Terms)', manualReason: 'the text only renders in a browser; read by the owner and recorded in the GitHubProjects entry on 2026-12-17' },
  'remotive-api': { url: 'https://raw.githubusercontent.com/remotive-io/remote-jobs-api/master/README.md', title: 'Remotive Remote Jobs API', extract: 'text' },
  'remoteok-api': { url: 'https://remoteok.com/api', title: 'Remote OK API legal notice', extract: 'remoteok-api' },
  'remoteok-legal': { url: 'https://remoteok.com/legal', title: 'Remote OK legal' },
  'jobicy-feed': { url: 'https://jobicy.com/jobs-rss-feed', title: 'Jobicy jobs feed and API fair use' },
  'arbeitnow-terms': { url: 'https://www.arbeitnow.com/terms', title: 'Arbeitnow terms (including API)' },
  'getonboard-api-help': { url: 'https://www.getonbrd.com/help/what-can-i-do-with-get-on-board-s-api', title: "Get on Board: what the public API is for" },
  'getonboard-terms': { url: 'https://www.getonbrd.com/pages/get-on-board-terms-and-conditions-agreement', title: 'Get on Board Terms and Conditions' },

  // Evidence for blocked sources (a change could mean the answer changed).
  'arbeitsagentur-terms': { url: 'https://www.arbeitsagentur.de/nutzungsbedingungen', title: 'Bundesagentur für Arbeit Nutzungsbedingungen' },
  'jobbank-terms': { url: 'https://www.jobbank.gc.ca/termsofuseemployer', title: 'Job Bank terms of use' },
  'schoolspring-terms': { url: 'https://www.schoolspring.com/termsofuse', title: 'SchoolSpring terms of use', manualReason: RENDERED_BY_SCRIPT },
  'k12jobspot-terms': { url: 'https://www.k12jobspot.com/TermsOfUse', title: 'K12JobSpot terms of use' },
  'apec-legal': { url: 'https://corporate.apec.fr/home/informations-legales-et-conditio.html', title: 'APEC informations légales' },
  'idealist-terms': { url: 'https://www.idealist.org/en/terms-of-service', title: 'Idealist Terms of Service' },
  'nhsjobs-terms': { url: 'https://www.jobs.nhs.uk/candidate/acceptable-use', title: 'NHS Jobs terms and conditions' },
  'mycareersfuture-terms': { url: 'https://employer.mycareersfuture.gov.sg/terms-of-use', title: 'MyCareersFuture terms of use', manualReason: RENDERED_BY_SCRIPT },
  'workswiss-legal': { url: 'https://www.arbeit.swiss/en/legal-information', title: 'work.swiss / Job-Room legal information' },
  'careerjet-api': { url: 'https://www.careerjet.com/partners/api/', title: 'Careerjet partner API' },
  'themuse-api-terms': { url: 'https://www.themuse.com/developers/api/v2/terms', title: 'The Muse API terms of use' },
  'workingnomads-terms': { url: 'https://www.workingnomads.com/terms-and-conditions', title: 'Working Nomads terms and conditions' },
  'climatebase-terms': { url: 'https://climatebase.org/terms-of-use', title: 'Climatebase terms of use', viaArchive: true },
  'yc-legal': { url: 'https://www.ycombinator.com/legal', title: 'Y Combinator terms of use (covers Hacker News)' },
  'hn-api': { url: 'https://raw.githubusercontent.com/HackerNews/API/master/README.md', title: 'Hacker News API', extract: 'text' },

  // Services we use to find employers (not job sources).
  'commoncrawl-terms': { url: 'https://commoncrawl.org/terms-of-use', title: 'Common Crawl Terms of Use' },
  'commoncrawl-index-api': { url: 'https://index.commoncrawl.org/', title: 'Common Crawl URL index server (CDX API)' },
  'wikimedia-terms': { url: 'https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use', title: 'Wikimedia Foundation Terms of Use (covers the Wikidata Query Service)' },
  'wikimedia-user-agent-policy': { url: 'https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy', title: 'Wikimedia Foundation User-Agent Policy' },
};

/** Platforms whose own terms bind only their paying customers, and whose career pages link none. */
function customerContract(documents: string[], note: string): SourceTermsReview {
  return {
    documents,
    finding: `${note} The vendor's terms are a contract with its customers (the employers); the public career pages we read link no terms of the vendor's, so nothing there binds visitors. robots.txt allows the pages.`,
    conditions: ['robots.txt and Crawl-delay', 'our crawler User-Agent', '"Employer site" link to each posting'],
  };
}

const REMOTE_OK: SourceTermsReview = {
  documents: ['remoteok-api', 'remoteok-legal'],
  finding: 'The API invites reuse: "You agree to link back with a web hyperlink or in-app hyperlink to our site on the page or app screen where you use the data from our APIs or site."',
  conditions: ['followed link back to the job on remoteok.com', 'name Remote OK as the source'],
};

/**
 * Services we query to find employers' career sites, not to take jobs from. Their robots.txt files
 * turn crawlers away (index.commoncrawl.org: Disallow: /; query.wikidata.org: Disallow: /sparql), but
 * both are documented APIs built for programs, so they're listed in RobotsPolicy's exempt prefixes
 * (the site owner agreed, 2026-09-28) and paced by HOST_PACING_RULES.
 */
export const DISCOVERY_TERMS: Record<string, SourceTermsReview> = {
  CommonCrawlIndex: {
    documents: ['commoncrawl-terms', 'commoncrawl-index-api'],
    finding: 'Common Crawl grants "a limited, non-assignable... license to access and use the Service", which it built "for anyone to access a comprehensive crawl of the Internet". The index server documents its query API ("See the PyWB CDX Server API Reference for more about the query API") and asks "Please do not overload the URL index server"; the terms forbid "interfering with or disrupting the Service". We read only URLs from it, never page content.',
    conditions: ['one query at a time, 3 seconds apart', 'our crawler User-Agent', 'URLs only: every employer page is then fetched under its own robots.txt'],
  },
  WikidataQueryService: {
    documents: ['wikimedia-terms', 'wikimedia-user-agent-policy'],
    finding: 'Wikidata is CC0. Wikimedia provides APIs "to enable users to programmatically interact with and reuse content", and forbids automated use "that is abusive or disruptive" or places "an undue burden on an API". The Query Service manual (mediawiki.org/wiki/Wikidata_Query_Service/User_Manual) allows each client "60 seconds of processing time each 60 seconds" and 5 parallel queries, and asks for a good User-Agent.',
    conditions: ['one query at a time, 5 seconds apart', 'User-Agent naming us with a contact URL', 'only organisations\' names and websites are kept'],
  },
};

/**
 * Sources whose terms we've read but haven't built yet, waiting on a key or an approval. Their
 * documents are checked with the rest, so a change shows up before we build.
 */
export const PLANNED_TERMS: Record<string, SourceTermsReview> = {
  CareerOneStop: {
    documents: ['careeronestop-licence', 'careeronestop-jobs-api', 'careeronestop-job-details-api', 'nlx-data-request'],
    finding: 'The licence accepted at registration lets COS Data "be used and displayed only for the specific purpose(s) identified by the licensee"; says "COS data will not be modified or altered in any manner"; requires "on each web page where COS data appears, appropriate attribution wording giving acknowledgement to both" the US Department of Labor Employment and Training Administration and the Minnesota Department of Employment & Economic Development; says Bing geocodes "cannot be stored, copied or shared"; and expires 36 months after the application. Since 27 August 2024 Jobs API access is "reviewed and approved by the NLx Research Hub Governance Board", and NLx names "job matching, and Artificial Intelligence (AI) use cases" among the uses that need a data request. The API suggests citing NLx as the source of the postings.',
    conditions: [
      'Jobs API access approved by NLx, besides the CareerOneStop key',
      'titles, employers, places and text shown exactly as given; a posting whose text would need contact details taken out is shown without its text',
      'every page showing its jobs credits the Department of Labor (ETA), Minnesota DEED and NLx',
      'no stored geocodes: we geocode places from their text',
      'used only for the purpose written in the application; its text kept out of AI prompts unless NLx approves AI use',
      'renewed before the licence expires (36 months); changes to our details sent to webservices@careeronestop.org',
    ],
  },
  CBOP: {
    documents: ['cbop-conditions'],
    finding: 'Poland\'s Ministry of Family and Social Policy lets anyone download the Central Job Offers Database (oferty.praca.gov.pl) free through a web service, once it receives these conditions filled in and signed with a Polish trusted profile or a qualified electronic signature (apicbop@praca.gov.pl). The form asks for the entity\'s registration numbers (NIP, REGON, KRS), the signatory, and the IP address the requests come from. The recipient undertakes "nie modyfikować treści danych zawartych w pobranych ofertach pracy" (not to modify the offers\' content) and "nie publikować nieaktualnych ofert pracy" (not to publish out-of-date offers). Downloads are allowed only from 17:00 to 07:00, at most 20 requests a night, with the database as of 16:00. Not built: signing is the site owner\'s decision.',
    conditions: [
      'signed conditions sent to the Ministry first',
      'offers shown exactly as given; a posting whose text would need contact details taken out is shown without its text',
      'offers no longer in the nightly download are removed',
      'at most 20 requests a night, between 17:00 and 07:00 Polish time, from the registered IP address',
    ],
  },
};

export const SOURCE_TERMS: Record<string, SourceTermsReview> = {
  Greenhouse: {
    documents: ['greenhouse-job-board-api', 'greenhouse-legal'],
    finding: "Greenhouse publishes the Job Board API openly (no key for reading jobs) for customers' job boards; its legal page has no website terms of use for visitors, only the customer subscription agreement.",
    conditions: ['robots.txt', 'link to the posting on the employer\'s board'],
  },
  Lever: {
    documents: ['lever-postings-api', 'lever-terms'],
    finding: 'Lever\'s Postings API says of published postings: "These jobs may be scraped by third parties." Its Terms of Service govern "a customer\'s acquisition and use" of Lever.',
    conditions: ['robots.txt', 'link to the posting on jobs.lever.co (jobs.eu.lever.co for EU boards)'],
  },
  Ashby: customerContract(['ashby-posting-api', 'ashby-terms'], 'Ashby documents a public Job Postings API for job boards and careers pages.'),
  Workable: customerContract(['workable-terms'], "Workable's terms set customers' obligations (\"Customer shall ensure...\")."),
  WorkableSearch: customerContract(['workable-terms'], "jobs.workable.com is Workable's public job search; its robots.txt allows search use (Content-Signal: search=yes) and the page links no terms."),
  Bamboo: {
    documents: ['bamboohr-terms'],
    finding: 'Blocked (2026-09-28): every careers page BambooHR serves, job list and job alike, carries <meta name="robots" content="noindex, follow">, asking search engines to keep them out of search. (Its terms bind only its customers: they must be accepted "by a natural person authorized to bind the applicable legal entity".)',
  },
  Breezy: customerContract(['breezy-terms'], "Breezy's terms \"exclusively govern your access to and use of the Breezy HR recruitment software\" (its customers)."),
  Recruitee: customerContract(['recruitee-terms'], "Recruitee's (Tellent's) terms are a subscription agreement with its Subscribers."),
  Personio: customerContract(['personio-terms', 'personio-xml-feed'], 'Employers switch on the XML feed we read in order to publish their jobs elsewhere ("Integrate jobs from Personio into your website via XML").'),
  Teamtailor: customerContract(['teamtailor-terms'], "Teamtailor's terms are the customer Agreement (\"If you get access to the Service prior to the start date of the Agreement, as outlined in the Order Form...\")."),
  Workday: {
    documents: ['workday-site-terms'],
    finding: 'Workday\'s website terms forbid "data mining, robots or similar data gathering or extraction methods designed to scrape or extract data from our Sites", but "Sites" means workday.com, its community, "Workday APIs" made available through those, and pages "that directly reference these Terms". Career sites (myworkdayjobs.com) show only the employer\'s privacy link and "© Workday"; the terms are linked only in the optional candidate sign-in step, which we never use.',
    conditions: ['robots.txt', 'no sign-in or account pages', 'link to the posting on the career site'],
  },
  OracleRecruiting: {
    documents: ['oracle-terms'],
    finding: 'Oracle\'s Terms of Use govern "the Oracle Web sites" (oracle.com), which we never use; customers\' Candidate Experience career sites link no Oracle terms. (They do forbid users of oracle.com from using robots on "any Oracle... computer systems".)',
    conditions: ['robots.txt', 'link to the posting on the career site'],
  },
  Taleo: {
    documents: ['oracle-terms'],
    finding: "Taleo career sections are Oracle-hosted customer sites; like Oracle Recruiting's they link no Oracle terms.",
    conditions: ['robots.txt', 'link to the posting'],
  },
  SuccessFactors: {
    documents: ['sap-terms'],
    finding: "SAP's terms forbid automated extraction from \"SAP Websites\", the sites SAP runs for its own products and community. Customers' career sites (*.jobs2web.com) link the employer's own legal page instead, not SAP's.",
    conditions: ['robots.txt', "the employer's own site terms (not yet checked employer by employer)"],
  },
  Phenom: {
    documents: ['phenom-terms'],
    finding: 'Phenom\'s website terms forbid crawlers on phenom.com, but "the Terms and Conditions do not apply to Phenom\'s platform as provided to its customers", which is what career sites are.',
    conditions: ['robots.txt'],
  },
  Eightfold: customerContract(['eightfold-aup'], "Eightfold's acceptable use policy covers use of its Services (\"reverse engineer, copy, disassemble, or decompile the Services\"), not reading public postings."),
  Paylocity: customerContract(['paylocity-api-terms'], "Paylocity's published terms cover its developer APIs and client services; its public job boards link none."),
  AdpWorkforceNow: {
    documents: ['adp-legal'],
    finding: 'ADP\'s terms let visitors use its sites but not "in a manner that sends more requests to ADP servers than a human can reasonably produce in the same period of time or collect or harvest any personally identifiable information".',
    conditions: ['at most one request every 5 seconds to ADP (HOST_PACING_RULES)', 'no personal data (contact details stripped)'],
  },
  AdpMyJobs: {
    documents: ['adp-legal'],
    finding: 'Same ADP terms as Workforce Now: human browsing pace, no harvesting of personal information.',
    conditions: ['at most one request every 5 seconds to ADP (HOST_PACING_RULES)', 'no personal data (contact details stripped)'],
  },
  Jobvite: {
    documents: ['jobvite-terms'],
    finding: 'Jobvite\'s Terms of Use forbid copying or scraping "these materials", but they govern "THIS WEBSITE LOCATED AT WWW.JOBVITE.COM" and "APPLY ONLY TO SITE ACCESS"; the career pages we read are on jobs.jobvite.com and link no Jobvite terms.',
    conditions: ['robots.txt', 'link to the posting'],
  },
  Cornerstone: customerContract(['cornerstone-terms'], 'Cornerstone\'s Terms of Use "govern your access to and use of cornerstoneondemand.com"; career sites are on csod.com.'),
  JazzHR: customerContract(['jazzhr-terms'], 'JazzHR\'s terms "govern a customer\'s acquisition and use" of JazzHR; we find companies through the job sitemap JazzHR lists in robots.txt for search engines.'),
  CareerPlug: {
    documents: ['careerplug-user-terms'],
    finding: "CareerPlug's user terms forbid only reverse engineering and accessing the Service \"to build a competitive service\" or copying its features (it's an applicant tracking system; we don't compete with it). We read its public job sitemaps (its own and its white-label portals', all named in every account's robots.txt) and accounts' public job lists, which carry their postings as JobPosting markup. The portals' pages (APS Career Portal, R365 Hire, OT Recruit, CareInHomes Jobs) link no terms of their own (R365 Hire: only Restaurant365's privacy policy).",
    conditions: ['robots.txt', 'link to the posting'],
  },
  Symplr: { documents: ['symplr-legal'], finding: 'symplr publishes no terms of use for its hosted career sites (only a legal and privacy notice); the career pages link none.', noTermsFound: true, conditions: ['robots.txt'] },
  HealthcareSource: { documents: ['symplr-legal'], finding: 'HealthcareSource Position Manager (pm.healthcaresource.com) is symplr\'s: symplr publishes no terms of use for its hosted career sites, the host has no robots.txt (404, 2026-10-04) and the career pages link no terms.', noTermsFound: true, conditions: ['robots.txt'] },
  AppliTrack: { documents: ['frontline-privacy'], finding: 'Frontline Education publishes no terms of use for AppliTrack, its school districts\' hiring sites (www.applitrack.com/{district}/onlineapp), only a privacy policy, and the sites link none; robots.txt disallows only /*/onlineapp/admin (2026-10-04). Its K12JobSpot job board is a different site, blocked by its own terms.', noTermsFound: true, conditions: ['robots.txt'] },
  BrassRing: { documents: [], finding: 'Infinite BrassRing publishes no terms for visitors and its career sites link none.', noTermsFound: true, conditions: ['robots.txt'] },
  PageUp: { documents: [], finding: 'PageUp publishes no website terms of use (only a privacy policy) and its career sites link none.', noTermsFound: true, conditions: ['robots.txt'] },
  Pinpoint: customerContract(['pinpoint-aup'], 'Pinpoint\'s Acceptable Use Policy is for its customers ("Every customer of ours agrees to abide by this AUP"): it limits how they use their subscription (no reselling, no probing its security, no accessing "data on the Pinpoint Service not intended for you"). Public postings are meant for the public; robots.txt allows the job pages and /postings.json (it disallows the policy page itself, which is read from the Internet Archive).'),
  GreetingHR: customerContract(['greetinghr-user-policy'], 'GreetingHR\'s only terms are its "integrated terms of use for corporate members" (기업회원 통합 이용약관): a contract with the firms that sign up to hire through it (제5조), whose prohibited acts are headed "members\' obligations" (제24조 회원의 의무). Career sites ({sub}.career.greetinghr.com) link only the employer\'s own privacy notice; their robots.txt allows every page but the application forms (/o/*/apply), and sites that disallow everything are left out by the robots check.'),
  Freshteam: customerContract(['freshworks-terms'], 'Freshteam is Freshworks\' ATS. Freshworks\' Terms of Service are "entered into by and between Freshworks Inc. ... and the person or entity placing an order for or accessing the Service" (the "Customer"), with Service Order Forms and Subscription Terms; nothing in them speaks to visitors of a customer\'s career page. The career sites\' robots.txt allows /jobs and disallows the rest, and they link no terms.'),
  Homerun: customerContract(['homerun-terms'], 'Homerun\'s Terms of Service "apply to all Homerun customers" and constitute its agreement with "any legal entity that uses our Services" (the "Customer"); nothing in them speaks to visitors or robots. Each career site links its job feed (feed.homerun.co/{slug}); that host has no robots.txt rules, and homerun.co\'s robots.txt allows every crawler.'),
  HRMDirect: customerContract(['clearcompany-terms'], 'HRMDirect is run by ClearCompany (its career pages say "Applicant Tracking System Powered by ClearCompany"); hrmdirect.com itself no longer answers. ClearCompany\'s terms are its subscription agreement with the employers that buy it (Order Forms, the "Subscriber"); the career sites have no robots.txt and link no terms of either.'),
  EmployerSites: {
    documents: ['swipeclock-terms'],
    finding: "Employers' own career sites. Each employer's terms are read from its job pages, and an employer whose terms forbid bots or reuse is left out (pageSignals/EmployerTerms.ts). Only job pages that carry schema.org JobPosting markup, which employers publish so search engines can list their jobs, become jobs. Most sites are on no platform with terms of its own; ApplicantStack's ({sub}.applicantstack.com, since 2026-10-10) belong to Swipeclock, whose Terms of Use are its subscription agreement with the \"Customer\" (order forms, access credentials, restrictions on the Customer and its Users) with no clause about robots or visitors; the career pages link no terms, and robots.txt allows /x/openings and /x/detail. d.vinci's sites ({sub}.dvinci-easy.com) link only the employer's own imprint and privacy pages, and d.vinci publishes no terms of use; onlyfy's ({sub}.onlyfy.jobs, New Work SE) link only the employer's imprint, and its robots.txt allows the job pages.",
    noTermsFound: true,
    conditions: ['robots.txt and Content-Signal of each site', "noindex and the employer's terms checked on every job page", 'only pages with JobPosting markup', 'one page at a time per site', 'link to the posting'],
  },
  GitHubProjects: {
    documents: ['github-api-terms'],
    finding: "Git projects (repositories) with open issues that maintainers marked as welcoming newcomers (good-first-issues / help-wanted-issues), read through GitHub's official REST repository-search API. Read 2026-12-17 from the GitHub Terms of Service, effective 2026-04-27 (pasted by the owner; the full text is not stored here). Section H (API Terms) applies: abuse or excessively frequent requests may suspend API access; API tokens may not be shared to exceed rate limits; the API may not be used to download data \"for spamming purposes, including ... selling GitHub users' personal information, such as to recruiters, headhunters, and job boards\"; GitHub offers paid subscription access for high-throughput use or resale of its Service. Section D.8: the Terms \"do not restrict lawful access to or use of the contents of public repositories by third parties\". Section D.9 (AI-training reciprocity) does not apply: nothing here trains an AI system on GitHub content. The unit is the project, not the issue: we keep only the repository's name, link, description excerpt (600 characters, e-mail addresses and @mentions stripped), language, topics, licence, star count and last push date; no issue, issue author, commenter or assignee is read or kept, so no user's personal information is collected. Each project links back to its page on GitHub. Owner's decision 2026-12-17: allowed. The portal lists issues and repositories, not users, so section H's personal-information clause is not engaged, and it is not resale of GitHub's Service.",
    conditions: ['official API only, never github.com pages', "our crawler's own User-Agent and robots.txt through scraperFetch", "the API's rate-limit headers are obeyed (10 search requests a minute without a token)", 'no personal data kept', 'link back to the issue on GitHub'],
  },
  Radancy: {
    documents: [],
    finding: "Large employers' own career sites built by Radancy (TalentBrew), on the employer's own domain (jobs.chipotle.com, careers.unitedhealthgroup.com). Radancy's terms cover radancy.com, and the career pages link no terms of Radancy's; each employer's own terms are read from its job pages (pageSignals/EmployerTerms.ts). robots.txt on these sites disallows only the search (/search-jobs/), and each site's sitemap.xml lists its job pages for search engines; only pages with JobPosting markup become jobs.",
    noTermsFound: true,
    conditions: ['robots.txt and Content-Signal of each site (never /search-jobs/)', "noindex and the employer's terms checked on every job page", 'only pages with JobPosting markup', 'one page a second per site', 'link to the posting'],
  },
  HiringThing: customerContract(['hiringthing-terms'], 'HiringThing\'s Terms of Service govern "the HiringThing website and all content, services and products available at or through the website, including ... the HiringThing job listing service": rules for customers\' job listings and accounts, a licence customers grant HiringThing to publish their postings, and a "Responsibility of Website Visitors" section that only disclaims responsibility for what is posted; nothing in them speaks to robots, scraping or reusing postings. hiringthing.com answers our crawler 403, so the terms are read from the Internet Archive. Career sites ({company}.hiringthing.com, and the same sites under partners\' domains: verahr-hiring.com, prismhr-hire.com) link no terms, their robots.txt allows everything but /admin and names a sitemap of every job page, and the job pages carry JobPosting markup.'),
  Softgarden: customerContract(['softgarden-terms', 'softgarden-legal'], 'softgarden\'s Terms of Use are a contract with the companies that use its platform (their job ads, accounts, billing and a data-processing agreement); nothing in them speaks to robots, scraping or reusing postings. Its legal notice\'s copyright clause ("The content of this website may not be copied, disseminated, changed or made available to third parties for commercial or private use without written permission by the publisher") covers softgarden.com and "the published content" whose copyright "belongs to softgarden GmbH". The career sites ({customer}.softgarden.io) present themselves as the employer\'s own: their imprint names the employer, and neither they nor their job pages link any softgarden terms. robots.txt allows the job pages (it closes /api/, /apply/ and the HR pages), each site\'s sitemap.xml lists them, and the job pages carry JobPosting markup. Set aside on 2026-09-29 for noindex vacancy lists loaded from /api/ and /rest/ and sitemaps without job pages; re-checked 2026-10-10: the sitemaps list the job pages, which are indexable (0 of 18 sampled carried noindex; each page\'s own robots meta and X-Robots-Tag are still checked), and the vacancy lists (still noindex on 9 of 30 sites) are never read.'),
  Avature: customerContract(['avature-terms'], 'Avature\'s terms ("You may not mirror any of the content from this site") cover "this Web site", avature.net; customers\' portals link no Avature terms.'),
  SmartRecruiters: {
    documents: ['smartrecruiters-candidate-terms'],
    finding: 'Blocked (decided 2026-09-28): the Candidate Terms of Use apply "when You use our Talent Acquisition Platform and our services" and forbid using "automatic means to access content or data from other users"; api.smartrecruiters.com/robots.txt admits only LinkedInBot to company postings, so SmartRecruiters decides who takes postings by machine, and reading them from the career pages would sidestep that.',
  },
  iCIMS: {
    documents: ['icims-terms'],
    finding: 'The website terms cover "www.icims.com or its related domains and subdomains (including... https://www.icims.com/en-gb/ and the iCIMS Community website)" and forbid robots there. Customer career portals are hosted for iCIMS\'s customers, link no iCIMS terms, and their robots.txt (served by iCIMS) allows all crawlers and lists a sitemap of job pages, blocking only login, candidate and referral pages: an invitation to crawl the job pages. Reviewed and allowed 2026-09-28.',
    conditions: ['robots.txt of each portal (never login, candidate or referral pages)', 'link to the posting on the portal'],
  },
  ApplicantPro: {
    documents: ['isolved-ta-terms'],
    finding: 'The terms cover all isolved Talent Acquisition websites and name among the Site\'s intended users "organizations... seeking to make available information regarding employment openings, on their behalf or other\'s behalf". Their only scraping clause ("Scraping or data mining the... Applicant Tracking System database") is in the AATS Terms, which "apply to any Employer that accesses or uses" the ATS, and protects the résumé database employers search. There is no rule on robots for visitors; career pages link no terms. Reviewed and allowed 2026-09-28. Career sites on isolved\'s other domains (isolvedhire.com, applicantpool.com, recruitpro.com: the same platform, each listed in its robots.txt sitemap index) link no terms either and allow crawling: checked 2026-09-29.',
    conditions: ['robots.txt', 'link to the posting', 'no résumé or candidate data'],
  },
  Rippling: {
    documents: ['rippling-terms'],
    finding: 'Blocked: the User Terms, linked from every job board, bind "Site Visitors" and forbid extracting data from Rippling "for use outside of the Rippling Services, including through automated tools... or as part of any data aggregation service".',
  },

  EURES: {
    documents: ['eures-legal'],
    finding: 'Reuse of EURES content is authorised provided the source is acknowledged; the EU logo may not be used.',
    conditions: ['credit EURES / European Labour Authority'],
  },
  HelloWork: {
    documents: ['hellowork-sitepolicy'],
    finding: 'Blocked (the owner\'s choice, 2026-09-28: operator details not published). Reposting is allowed with the source named ("出所を明記せずに転載を行うことを禁止します"), no images, maps or members-only information, the reposting site\'s 事業者名・所在地・電話番号 shown, listings kept current and withdrawn ones taken down promptly.',
    conditions: [
      'credit Hello Work Internet Service',
      'operator name, address and phone on the site (Contact page)',
      "operator's business name on the pages that search or show its jobs (not built yet)",
      'drop postings 3 days after Hello Work stops listing them',
      'text only (no images, maps or members-only information)',
      'correct or delete promptly when the ministry, a labour bureau or Hello Work asks',
      'use only for matching job seekers and employers',
    ],
  },
  Platsbanken: {
    documents: ['jobtech-openapi'],
    finding: 'The JobSearch API states "Ads are licensed under CC0".',
    conditions: ['credit Platsbanken / Arbetsförmedlingen (courtesy)'],
  },
  TaiwanJobs: {
    documents: ['taiwan-dataset', 'taiwan-ogdl'],
    finding: "Taiwan Jobs' job list is a government open dataset under the Open Government Data License, version 1.0, which allows reuse with attribution.",
    conditions: ['credit Taiwan Jobs, Workforce Development Agency'],
  },
  TeachingVacancies: {
    documents: ['teachingvacancies-terms', 'ogl-v3'],
    finding: 'Listings "are published under the Open Government Licence", free to "publish on external sites"; the API gives a job\'s source data only when a referrer is given.',
    conditions: ['OGL attribution', 'send our Referer'],
  },
  CalCareers: {
    documents: ['calhr-conditions'],
    finding: "CalHR's conditions of use treat site information as public record and don't restrict reuse (only some copyrighted images need permission).",
    conditions: ['credit CalCareers'],
  },
  NYCCityJobs: {
    documents: ['nyc-terms-of-use'],
    finding: "The City of New York's own jobs site. Its robots.txt allows the job pages and lists a sitemap of every vacancy; each page carries JobPosting data. The NYC.gov terms its pages link ask only for lawful use and no disruption (\"By accessing NYC.gov, you agree that you will not... disrupt NYC.gov or its servers\"), with nothing against automated access or reuse. The same postings are published as open data (NYC Open Data, Jobs NYC Postings).",
    conditions: ['one page a second, only new or changed pages', 'our crawler User-Agent', 'link to each posting on cityjobs.nyc.gov', 'credit NYC Jobs'],
  },
  NYSStateJobs: {
    documents: [],
    finding: "New York State's own jobs site (StateJobsNY, run by the Department of Civil Service). It has no robots.txt rules, and its pages link no terms of use: only a privacy policy about what the site logs, and the state portal's website disclaimer (ny.gov) is about outside links. Vacancies are public notices of state jobs.",
    noTermsFound: true,
    conditions: ['one page a second, only new vacancies', 'our crawler User-Agent', 'no contact details from the pages', 'link to each vacancy on statejobs.ny.gov', 'credit StateJobsNY'],
  },
  EdJoin: { documents: [], finding: 'EdJoin (a county office of education) publishes no terms of use we could find; robots.txt allows the pages we read.', noTermsFound: true, conditions: ['robots.txt', 'credit EdJoin'] },
  ChileBNE: { documents: [], finding: "Chile's Bolsa Nacional de Empleo publishes no terms of use we could find; we keep only its own and public-sector offers.", noTermsFound: true, conditions: ['robots.txt', 'no partner-board offers', 'credit BNE'] },
  USAJobs: {
    documents: ['usajobs-terms-of-use', 'usajobs-api-terms'],
    finding: "The developer site's terms of use are a government system-use notice (authorized users; no misuse). The API terms of service, accepted when requesting a key, forbid renting, selling or creating derivative works of the API data (read from a summary; the page renders only in a browser). Not running: its key is invalid.",
    conditions: ['send the registered email as User-Agent', 'no resale of the data', 're-read the API terms when the key is renewed'],
  },
  NAV: {
    documents: ['nav-api-terms', 'nav-feed-docs', 'nav-site-terms'],
    finding: 'NAV\'s API terms: "Alle kan bruke tenesta" (anyone may use the service), and consumers "har rett til å republisere og vise mottekne jobbannonsar på sine tenester" (may republish and display the ads). An ad must leave our results "straks" (at once) when it turns inactive or is deleted at NAV, and change at once when it changes; its apply function must "djuplenkje direkte til systemleverandørs søknadsfunksjon" (link straight to the application of the system it came from). We become a separate controller of the personal data in the ads. The feed documentation: the public token "can be used for experiments"; a private token needs registering, with "a written confirmation that you agree to the terms of use". The site itself forbids "automatiserte tjenester (roboter, spidere, indeksering m.m.)" without written consent, so we never read its pages. Not running until NAV issues our token.',
    conditions: [
      'only the feed API, with the token NAV issues us (NAV_FEED_TOKEN); never the site\'s pages',
      'inactive ads deleted as soon as the feed shows them (checked every 2 minutes); changed ads fetched again',
      'every NAV ad taken down if the feed can\'t be read for a day',
      'links go to the application the ad names, or else to the ad on arbeidsplassen.nav.no',
      'contact lists (names, emails, phone numbers) not kept; emails and phone numbers taken out of the text',
    ],
  },
  FranceTravail: {
    documents: ['francetravail-cgu', 'francetravail-licence'],
    finding: 'Offers are shared through an API with partners who accept the reuse licence ("à l\'exception des données de contact") and "pourront être réutilisées pour tout usage et notamment être rediffusées sur des sites tiers". Not running until keys are set.',
    conditions: ['accept and follow the reuse licence (read by hand)', 'no contact data'],
  },

  Adzuna: {
    documents: ['adzuna-api-terms'],
    finding: 'Permitted uses include "Publishing Adzuna ad listings", acknowledged as Adzuna\'s ("Jobs by Adzuna"); a standard key allows 25 calls a minute, 250 a day, 1,000 a week and 2,500 a month.',
    conditions: ['"Jobs by Adzuna" credit (logo still to add)', 'ApiCallLedger limits'],
  },
  Jooble: {
    documents: ['jooble-api', 'jooble-terms'],
    finding: "The partner API (with our key) supplies listings to publish; jooble.org's own site terms forbid bots, so we never open its pages.",
    conditions: ['API only', 'credit Jooble'],
  },
  JoobleV2: {
    documents: ['jooble-api', 'jooble-terms'],
    finding: 'Same partner API as Jooble, with a second key.',
    conditions: ['API only', 'credit Jooble'],
  },
  Reed: {
    documents: ['reed-jobseeker-api', 'reed-policies'],
    finding: "Reed's Jobseeker API is offered to developers with a key; its API terms are accepted at sign-up and aren't published, so they're the one part not checked here.",
    conditions: ['credit Reed', 'check the sign-up API terms (owner)'],
  },
  Himalayas: {
    documents: ['himalayas-api', 'himalayas-terms'],
    finding: 'The API invites reuse: "APIs can be used to backfill other remote job boards... please link back to the URL found on Himalayas AND mention Himalayas as the original source. Please do not submit Himalayas jobs to third-party websites, including... Google Jobs". Its site terms forbid scraping the site itself, which we don\'t.',
    conditions: ['link back and name Himalayas', 'no JobPosting markup for Google Jobs', 'API only'],
  },
  Remotive: {
    documents: ['remotive-api'],
    finding: 'Link back to the URL found on Remotive and mention Remotive; no resubmitting its jobs to third-party job sites; no more than 2 requests a minute, about 4 fetches a day.',
    conditions: ['link back and name Remotive', 'one fetch a day', 'no JobPosting markup for Google Jobs'],
  },
  JobicyRSS: {
    documents: ['jobicy-feed'],
    finding: '"Most integrations, including job boards... can use the public API without a separate agreement"; keep Jobicy as the original source with its URL and poll at most hourly.',
    conditions: ['keep the Jobicy URL and name', 'at most one fetch an hour'],
  },
  ArbeitNow: {
    documents: ['arbeitnow-terms'],
    finding: 'API use is allowed with a link back: "You also agree to providing a link back to Arbeitnow.com on your platform."',
    conditions: ['link back to arbeitnow.com'],
  },
  GetOnBoard: {
    documents: ['getonboard-api-help', 'getonboard-terms'],
    finding: 'The public API is for this: "Display published jobs on another site. Build a custom job search or job board using public listings."',
    conditions: ['credit Get on Board'],
  },
  RemoteOK: REMOTE_OK,
  RemoteOKDeveloper: REMOTE_OK,
  RemoteOKSupport: REMOTE_OK,
  RemoteOKMarketing: REMOTE_OK,
  RemoteOKDesign: REMOTE_OK,
  RemoteOKProduct: REMOTE_OK,
  RemoteOKData: REMOTE_OK,
  RemoteOKSales: REMOTE_OK,
  RemoteOKFinance: REMOTE_OK,
  RemoteOKHR: REMOTE_OK,
  RemoteOKLegal: REMOTE_OK,
  RemoteOKOperations: REMOTE_OK,
  RemoteOKWriting: REMOTE_OK,
  RemoteOKEducation: REMOTE_OK,

  // Blocked sources whose rule is written down (the rest are job boards without permission).
  Arbeitsagentur: { documents: ['arbeitsagentur-terms'], finding: 'Blocked: "Robots, Webspider oder ähnliche Technologien einzusetzen" is prohibited.' },
  JobBank: { documents: ['jobbank-terms'], finding: 'Blocked: no "script, robot, spider, Web crawler, screen scraper".' },
  SchoolSpring: { documents: ['schoolspring-terms'], finding: 'Blocked: no extracting data "using automated processes such as bots and webcrawlers".' },
  K12JobSpot: { documents: ['k12jobspot-terms'], finding: 'Blocked: no "data mining, robots, or similar data gathering".' },
  APEC: { documents: ['apec-legal'], finding: 'Blocked: extracting a substantial part of its offers is forbidden.' },
  Idealist: { documents: ['idealist-terms'], finding: 'Blocked: no scraping, copying or republishing its data.' },
  IdealistNonprofitJobs: { documents: ['idealist-terms'], finding: 'Blocked: no scraping, copying or republishing its data.' },
  IdealistVolunteerOpportunities: { documents: ['idealist-terms'], finding: 'Blocked: no scraping, copying or republishing its data.' },
  JobForGood: { documents: ['idealist-terms'], finding: 'Blocked: reads idealist.org.' },
  NHSJobs: { documents: ['nhsjobs-terms'], finding: 'Blocked: personal, non-commercial extracts only.' },
  MyCareersFuture: { documents: ['mycareersfuture-terms'], finding: 'Blocked: no reproducing or displaying without written permission.' },
  JobRoom: { documents: ['workswiss-legal'], finding: 'Blocked: reproduction only with prior written consent.' },
  Careerjet: { documents: ['careerjet-api'], finding: "Blocked: each call must carry the real visitor's IP and browser (live searches only)." },
  TheMuse: { documents: ['themuse-api-terms'], finding: 'Blocked: registered app required; no cloning Muse content.' },
  WorkingNomads: { documents: ['workingnomads-terms'], finding: 'Blocked: job board without permission; its JSON feed is undocumented.' },
  ClimateBase: { documents: ['climatebase-terms'], finding: 'Blocked: job board without permission; bots faster than a human are forbidden and the site now blocks them.' },
  Hireology: { documents: ['hireology-terms'], finding: 'Blocked: job pages link the Terms of Use, which forbid copying or republishing the Site\'s content without written consent.' },
  HackerNewsWhoIsHiring: { documents: ['yc-legal', 'hn-api'], finding: 'Blocked: YC\'s terms cover all ycombinator.com subdomains and forbid scraping or distributing Site Content except as expressly authorized; the API grants access only.' },
};
