# Scraper compliance review

The source-by-source review behind [ScrapingPolicy.md](ScrapingPolicy.md), done 2026-09-28. It records what each source's terms say and what we decided. This is an engineering reading of published terms, not legal advice.

## Outcome

Of the 8.3M jobs in the search index, 2.46M came from sources we may not use, and they are deleted at the next server start (`SourcePurge.ts`). About 5.84M remain, most from employers' own career sites, EURES, Hello Work and partner APIs. Hello Work's 1.15M of them stay out of search until the operator details its terms require are published.

| Removed | Jobs | Why |
|---|---|---|
| Arbeitsagentur | 904k | Terms forbid robots and spiders; no official API |
| Careerjet | 648k | API serves live searches only (real visitor IP and browser on each call); we sent 127.0.0.1 |
| UKG | 135k | robots.txt disallows the pages that list jobs |
| MyCareersFuture | 89k | Workforce Singapore's terms forbid reproducing or displaying content without permission |
| Job-Room | 84k | SECO holds copyright in the ads; reproduction needs consent |
| Job Bank | 67k | Terms forbid robots, spiders and screen scrapers |
| SchoolSpring | 63k | PowerSchool's terms forbid bots and web crawlers |
| BNE Chile partner offers | 62k | Other job boards' listings carried by BNE; no permission from those boards |
| K12JobSpot | 41k | Terms forbid data mining and robots |
| Job boards without permission (about 60 components) | 183k | ClimateBase, HealthECareers, BioSpace, Built In, EthicalJobs, charity, impact and arts boards, We Work Remotely, YM Careers boards, and more |
| NHS Jobs | 12k | Terms allow personal, non-commercial use only |
| Workforce Australia, LinkedIn | 14k | robots.txt |
| The Muse | 2.5k | API terms need a registered app; no cloning of content |
| Idealist (4 scrapers), APEC, JSearch, TheirStack | ~2k | Terms forbid scraping; resold data |
| Jooble descriptions over 300 characters | 83 | Read from jooble.org pages, whose terms forbid bots |

## Terms checked

**Terms forbid our use**
- **Arbeitsagentur:** "Robots, Webspider oder ähnliche Technologien einzusetzen" is prohibited (§2a) ([terms](https://www.arbeitsagentur.de/nutzungsbedingungen)). The BA has no official API; its data sharing goes to partners with an HR-BA-XML agreement. EURES carries many German public-employment jobs legitimately.
- **Job Bank:** no "script, robot, spider, Web crawler, screen scraper" ([terms](https://www.jobbank.gc.ca/termsofuseemployer)). Its [open-data files](https://open.canada.ca/data/en/dataset/ea639e28-c0fc-48bf-b5dd-b8899bd43072) are a licensed alternative, but they're monthly snapshots of past postings, not live openings.
- **SchoolSpring:** no extracting data "using automated processes such as bots and webcrawlers" ([terms](https://www.schoolspring.com/termsofuse)).
- **K12JobSpot:** no "data mining, robots, or similar" ([terms](https://www.k12jobspot.com/TermsOfUse)).
- **APEC:** extracting a substantial part of its offers is forbidden ([legal](https://corporate.apec.fr/home/informations-legales-et-conditio.html)).
- **Idealist:** no scraping, copying or republishing its data ([terms](https://www.idealist.org/en/terms-of-service)).
- **NHS Jobs:** extracts for "personal non-commercial use" only; no copying, republishing or display without prior written agreement ([terms](https://www.jobs.nhs.uk/candidate/acceptable-use)).
- **MyCareersFuture:** content may not be reproduced, republished or displayed without WSG's prior written permission ([terms](https://employer.mycareersfuture.gov.sg/terms-of-use)).
- **Job-Room / work.swiss:** SECO holds the copyright in job ads; elements may be reproduced only with prior written consent ([legal](https://www.arbeit.swiss/en/legal-information)).
- **The Muse:** a registered app is required; no cloning of Muse content; no web scraping ([API terms](https://www.themuse.com/developers/api/v2/terms)).
- **Jooble site:** no spiders, bots or crawlers; no copying content for republication ([terms](https://jooble.org/info/terms)). The partner API is separate and still used.
- **Himalayas site:** no data mining, robots or screen scraping ([terms](https://himalayas.app/terms)). The public API invites reuse ("APIs can be used to backfill other remote job boards") with a link back and credit, and no submitting its jobs to Google Jobs, LinkedIn or Jooble ([API](https://himalayas.app/api)). We use only the API.

**Allowed, on conditions we now meet**
- **EURES:** reuse allowed with acknowledgement of the source ([legal notice](https://eures.europa.eu/legal-notice_en)).
- **Hello Work:** reposting allowed if we:
  - credit the Hello Work Internet Service;
  - leave out images, maps and restricted information;
  - show the site operator's business name, address and phone number;
  - keep listings current and remove withdrawn ones promptly;
  - act on correction requests ([site policy](https://www.hellowork.mhlw.go.jp/info/sitepolicy.html)).

  Its API service is only for licensed placement agencies and forbids public display, so we use the public site within the reposting rules.
- **Adzuna:** "Publishing Adzuna ad listings" is a permitted use. Conditions: acknowledge Adzuna ("Jobs by Adzuna", at least 116×23 px, with its logo linked); stay within 25 calls a minute, 250 a day, 1,000 a week and 2,500 a month ([terms](https://developer.adzuna.com/docs/terms_of_service)). We had been making up to 240 calls a day, every day.
- **Remotive:** link back and name Remotive; no resubmitting to other job sites; at most 2 calls a minute, and it recommends at most 4 fetches a day ([terms](https://github.com/remotive-io/remote-jobs-api)).
- **Jobicy:** job boards may use its feed without a separate agreement. Conditions: keep Jobicy as the source with its URL; poll no more than hourly ([terms](https://jobicy.com/jobs-rss-feed)).
- **Remote OK:** link back to Remote OK where its data is used ([legal](https://remoteok.com/legal)).
- **Arbeitnow:** API use requires "a link back to Arbeitnow.com on your platform" ([terms](https://www.arbeitnow.com/terms)).
- **Teaching Vacancies:** listings are under the Open Government Licence. The API gives a job's source data only to requests that name a referrer ([terms](https://teaching-vacancies.service.gov.uk/pages/terms-and-conditions)).
- **CalCareers:** content is California public record; no reuse restriction ([conditions](https://www.calhr.ca.gov/conditions-of-use)).
- **ADP career sites:** no more requests "than a human can reasonably produce", and no harvesting personal data ([terms](https://www.adp.com/legal.aspx)).
- **Other hosted career sites:** see the second pass below. It found Hireology's job pages bound by terms forbidding republication, and paused four platforms whose terms may reach us.

**Pending the provider's permission**
- **Careerjet:** `user_ip` and `user_agent` are required and must be those of "the user whose action(s) triggered the API call" ([API](https://www.careerjet.com/partners/api/)). It's a publisher API for live searches, with no bulk or stored use. We'd need Careerjet's written permission to store results in advance.

**Not verified**
- **Reed:** API terms are agreed at sign-up and not public.
- **EdJoin and BNE Chile:** no terms page found. Both are public-sector boards, and robots.txt allows our pages.

## Changes made

- **Honest identity:** one User-Agent for every request, set in `scraperFetch`. Browser strings are refused, and per-scraper User-Agent headers were removed from 84 files. Geocoding requests identify the site too.
- **Request pacing:** robots.txt `Crawl-delay` honoured for every site; ADP paced at 5 seconds; Adzuna capped by a persistent call ledger.
- **Stopped scraping pages we have no right to:** the jooble.org detail-page fetch and the terra.do fallback in the ATS scrapers are gone.
- **Personal data:** email addresses and phone numbers are removed from descriptions, both stored and shown.
- **Credits and contact:**
  - each job tile credits its source, and the job drawer names it;
  - a Sources page and a Contact page were added, linked beside Tag cloud;
  - `/api/site-info` serves the operator details and the blocked list.
- **Blocked sources:** 84 components, each with a DISABLED note in its files. The purge deletes their jobs, index rows, cached pages and old JSON caches.

## Terms double-check (second pass, 2026-09-28)

Every source now has its terms documents on record: 72 documents, snapshots in `server/terms/`, and the finding for each source in `server/src/scraping/core/terms/SourceTerms.ts`. For each employer platform I read:
- the vendor's terms, looking for what they cover and any clause about robots, scraping or copying;
- a sample career page, looking for which terms it links.

**Newly blocked**

| Source | Jobs | Why |
|---|---|---|
| Hireology | 9.8k | Its job pages link its Terms of Use ("See our Privacy Policy and Terms of Use"), which makes them part of "the Site". The Site's content "may not be copied, distributed, republished… without the prior written consent of Hireology". |
| Rippling | 22 | Its job boards link the User Terms (readable at static-assets.ripplingcdn.com). They bind "Site Visitors" and forbid extracting data "for use outside of the Rippling Services, including through automated tools… or as part of any data aggregation service". |
| SmartRecruiters | 252k | Decided after review: the Candidate Terms of Use forbid "automatic means to access content or data from other users", and api.smartrecruiters.com/robots.txt admits only LinkedInBot to company postings. Reading them from the career pages would sidestep the vendor's evident choice. |
| Hello Work | 1.15M | The owner's choice. Reposting requires publishing the operator's business name, address and phone number, and naming the operator where its jobs are listed. |
| Hacker News "Who is hiring" | 214 | Y Combinator's terms cover "the Y Combinator website (including all subdomains)", Hacker News included. They forbid copying, scraping or distributing Site Content "except as expressly authorized"; the API grants access, not republication. |

**Paused** (not scraped, hidden from search, kept until answered)

| Source | Jobs | The clause |
|---|---|---|

**Checked and fine**

| Platform(s) | Why |
|---|---|
| Greenhouse, Ashby, Workable, BambooHR, Breezy, Recruitee, Personio, Teamtailor, Eightfold, Paylocity, JazzHR, Avature | Their terms are customer contracts, or cover only the vendor's own website. Their career pages link no vendor terms. |
| Lever | Its API docs say "These jobs may be scraped by third parties." |
| ApplicantPro/isolved (decided after review) | Its only scraping clause is in the AATS Terms, which "apply to any Employer that accesses or uses" the ATS, and protects the résumé database. The general terms have no rule on robots, and name organisations "seeking to make available information regarding employment openings, on their behalf or other's behalf" as intended users. |
| iCIMS (decided after review) | Its website terms' "related domains and subdomains" read literally include customer portals. But the portals link no iCIMS terms, and their robots.txt, served by iCIMS, allows all crawlers and lists a job sitemap; we keep out of the login, candidate and referral pages it blocks. |
| Workday | Its site terms forbid scraping "our Sites": workday.com, and pages "that directly reference these Terms". Career sites reference them only in the optional candidate sign-in, which we don't use. |
| Oracle, Taleo | Oracle's terms cover "the Oracle Web sites"; customer career sites link none. |
| SuccessFactors | SAP's terms cover SAP's own sites; career sites link the employer's legal page. |
| Phenom | Its terms say they "do not apply to Phenom's platform as provided to its customers". |
| Cornerstone | Its terms cover cornerstoneondemand.com only. |
| Jobvite | Its terms cover www.jobvite.com only; the career pages are on jobs.jobvite.com. |
| CareerPlug | Its terms bar only reverse-engineering and building a competing service. |
| ADP | Its terms allow human browsing pace, with no harvesting of personal data. We keep to 5 seconds between requests. |
| symplr, PageUp, BrassRing | No visitor terms found. |
| AppliTrack (Frontline's school-district hiring sites, www.applitrack.com/{district}/onlineapp) | Frontline publishes no terms for these sites, only a privacy policy (2026-10-04); the pages link none; robots.txt disallows only `/*/onlineapp/admin`. Frontline's K12JobSpot board stays blocked by its own terms. |
| HealthcareSource (symplr's Position Manager, pm.healthcaresource.com) | No visitor terms found; no robots.txt (404, 2026-10-04); the career pages link none. Internal-only postings and `{client}_i` internal portals are left out. |

Government and partner sources were confirmed from their own text:
- **Reuse allowed:**
  - JobTech's API spec says "Ads are licensed under CC0".
  - France Travail: offers "pourront être réutilisées pour tout usage et notamment être rediffusées sur des sites tiers".
  - Get on Board: "Display published jobs on another site. Build a custom job search or job board using public listings."
- **Conditions as recorded earlier:** Adzuna, Himalayas, Remotive, Remote OK, Jobicy, Arbeitnow, EURES, Hello Work, Teaching Vacancies.

**Read by hand at each review** (no machine-readable copy): Breezy's terms, the USAJOBS API terms, France Travail's reuse licence, SchoolSpring's and MyCareersFuture's terms.

**More on the paused three** (looked at again the same day):
- **SmartRecruiters:**
  - The candidate terms date from 2019, and the career pages don't link them.
  - api.smartrecruiters.com/robots.txt admits only LinkedInBot to company postings, so SmartRecruiters decides which services take postings by machine; it also sells job-board distribution.
  - Reading the same postings from the HTML career pages sidesteps that. This is the strongest reason to ask first.
  - 15 employers on our list (Bosch, City of Philadelphia, Avery Dennison, Expeditors, MicroStrategy and others) are disallowed in www.smartrecruiters.com/robots.txt.
- **iCIMS:**
  - The website terms' examples of "related domains and subdomains" are iCIMS's own sites (en-gb, community).
  - Each portal's robots.txt, served by iCIMS, allows all crawlers, lists a job sitemap and blocks only login, candidate and referral pages.
  - The portals link no iCIMS terms.
- **ApplicantPro:**
  - The scraping clause is in the AATS Terms, which "apply to any Employer that accesses or uses" the applicant tracking system; the "database" is the résumé bank employers search.
  - The general terms have no robot rule, and name "organizations… seeking to make available information regarding employment openings, on their behalf or other's behalf" among the Site's intended users.

## Employers' own sites (third pass, 2026-09-28)

The first two passes read each platform's terms. This pass asked what the employers themselves say on the pages we link to. We sampled 378 job pages (one per employer, up to 20 per platform, 26 platforms), the 77 terms pages they link, and 241 robots.txt files. All were fetched as JobSearchForGoodBot, with robots.txt honoured.

**The legal reading.** This is an engineering summary, not legal advice.
- **Access:** public pages, no login, an honest crawler that obeys robots.txt and paces itself. US anti-hacking law doesn't reach this (hiQ v. LinkedIn, 2022; Van Buren, 2021).
- **Contract:** a site's terms bind a visitor only with notice (Nguyen v. Barnes & Noble). Meta v. Bright Data (2024) turned on Meta's terms not covering logged-off use. But many employer terms cover mere access ("by accessing this site"), and reading them gave us actual notice. In the EU, a site may restrict reuse by contract even without an IP right (Ryanair v. PR Aviation, CJEU 2015). So where an employer's job pages link terms forbidding bots or reuse, we leave the employer out.
- **Copyright:** job ads are the employer's (thin) copyright works.
  - Showing an excerpt with a link is what search engines do. In Germany, publishing without technical barriers counts as consent to customary search-engine use (BGH, Vorschaubilder, 2010).
  - Showing the full text is weaker ground unless the page offers it. JobPosting structured data is that offer.
  - Hence rule 14: full text only where offered.
- **EU database right:** an employer's own list of jobs is data it created, which the right doesn't protect (BHB v. William Hill). A job search engine infringes only if it harms the maker's investment (CV-Online v. Melons, CJEU 2021).
- **AI use:** EU copyright law's text-and-data-mining exception yields to a machine-readable opt-out. We treat `Content-Signal: ai-input=no` as one.

**What the sample found**
- **BambooHR:** all 20 employers' pages carry `noindex, follow`. It's a platform-wide setting, on the job list and every job. BambooHR is blocked (39.7k jobs).
- **Other employers opting out page by page (14 of 358 pages):**
  - Lever: 3 of 20. Set per posting; the same employer's other postings were indexable.
  - Oracle Recruiting: 4 of 13, all "noindex, nofollow".
  - One page each on Greenhouse (Fivetran), Recruitee (meta tag and X-Robots-Tag), Workable ("none"), Teamtailor, SuccessFactors (JetBlue) and Avature (X-Robots-Tag).
- **robots.txt Content-Signal:**
  - Workable (apply. and jobs.workable.com) and Teamtailor career sites send `search=yes, ai-train=no, ai-input=yes`.
  - A Teamtailor employer that hid its site from search engines (AED Groupe) sends `search=no, ai-train=no, ai-input=no`.
- **Employers' terms:** 69 of the 378 pages link terms; SuccessFactors sites, on the employer's own domain, most often.
  - **Bots forbidden:** CenterPoint Energy, Halliburton, XPO, McCormick, Consumers Energy, Bloomberg, Asana and Airbnb. Oracle's careers terms bring in the Oracle.com terms: "You agree not to use any robot, spider, scraper or other automated means to access the Site... without Oracle's express written permission."
  - **Personal, non-commercial use only:** New York Life, Datadog, Halliburton, ExxonMobil and Cargolux.
  - **Reproduction needs permission:** 360T, Aily Labs, abcfinlab, AfB, Augenklinik Rendsburg.
  - **Permission needed only beyond what copyright law allows:** Additiv and three German imprints. This wording restates the law, so these employers are kept (decided below).
  - Workday, iCIMS, Paylocity, ADP, Ashby (rendered by script), Breezy, Jobvite and symplr pages link no terms.
- **JobPosting markup:** 192 of the 378 pages carry it.

**Decisions** (the site owner, 2026-09-28): honour noindex and `search=no` for every scraper; block BambooHR; leave out employers whose linked terms forbid bots or reuse; offer employers removal within 2 business days; show full descriptions only where the page offers them.

Also decided: keep employers whose notice asks permission only for uses "außerhalb der Grenzen des Urheberrechtes" (outside the limits of copyright law), Additiv included. The sentence forbids nothing the law allows, and an employer without it has exactly the same copyright. So leaving these employers out would drop some German and Swiss employers at random without making us cleaner. What we do with their postings is within German copyright law's limits:
- the stored text is read by machine (the mining exception, and the notice is no opt-out);
- the browser gets an excerpt with a link;
- the full text is shown only where the page's JobPosting markup offers it. The rules are 12 to 14 in ScrapingPolicy.md, carried out in `server/src/scraping/core/pageSignals/`.

**Test run on the scratch copy** (155 jobs from 12 sources):
- The check found noindex on Aleph's Lever posting; the tag sits about 700KB into the page, behind Lever's inline styles.
- It found `search=no` on AED Groupe's Teamtailor site.
- It left out Samsara (bots), Ripple (its licence excludes "data mining, robots or similar data gathering"), Databricks, Oceaneering, Baseit and abcfinlab (reproduction). XPO went through `EMPLOYER_BLOCKS`.
- It found three more German imprints with the "beyond copyright law" wording (kept).

## New sources and platforms (fourth pass, 2026-09-28)

Each was read through our crawler (robots.txt first), and each one's terms are snapshotted in `server/terms/`.

**Built**
- **NYC Jobs** (cityjobs.nyc.gov): robots.txt allows the job pages, and the sitemap lists every open vacancy. Its job pages carry JobPosting markup and link the NYC.gov terms of use, which don't forbid our use. Unchanged pages are replayed from the cache.
- **Pinpoint** (`{slug}.pinpointhq.com/postings.json`): robots.txt allows the feed. Pinpoint's acceptable-use policy (read from the Internet Archive, since its site turns our crawler away) binds its customers, and the career pages link no terms of Pinpoint's.
- **NAV** (Norway), waiting for a token:
  - The API terms (`vilkar-api`) say "Alle kan bruke tenesta" (anyone may use the service), and allow consumers to republish and display the ads.
  - The conditions:
    - remove an ad "straks" (at once) when it turns inactive;
    - update it at once when it changes;
    - deep-link its apply button to the application of the system it came from;
    - act as a separate controller of the personal data in the ads.
  - The feed documentation says the public token is "for experiments"; a private token needs written acceptance of the terms.
  - The site's own terms forbid "automatiserte tjenester (roboter, spidere, indeksering m.m.)" without written consent, so we use only the API.
  - The sync (`NavFeedSync.ts`) polls every 2 minutes. It deletes closed ads at once and takes every NAV ad down if the feed can't be read for a day. A trial against the live feed with the public token read the last 2 hours of the feed and fetched about 40 ads, with nothing stored.

**Terms read, not built yet**
- **CareerOneStop** (US Department of Labor; run by Minnesota DEED). The click licence accepted at registration says:
  - COS data may be used "only for the specific purpose(s) identified by the licensee";
  - "COS data will not be modified or altered in any manner";
  - every page showing it must credit both the Department of Labor (ETA) and DEED;
  - Bing geocodes "cannot be stored";
  - the licence lasts 36 months.

  Since August 2024, the NLx Research Hub approves access to the Jobs API. NLx lists job matching and AI use among the uses that need a request. careeronestop.org answers our crawler with 403, so its pages were read from the Internet Archive; the licence text matches the copy the site owner accepted. Recorded in `PLANNED_TERMS`.

**Platforms reviewed, not used**
- **Civil Service Jobs (UK):** a bot check, and `noindex` pages. Needs a feed or permission from the Cabinet Office.
- **PeopleAdmin (PowerSchool):** robots.txt disallows every crawler but a few named ones. Needs PowerSchool to allow ours.
- **Jobtrain:** clean, but only 7 employers found; deferred.
- **Paycom and Dayforce:** Paycom's robots.txt allows single postings but not the job list we'd need to find them. Dayforce's job search API answers our crawler with 403.

**Other European public job services** (where EURES is thin, 2026-09-28). EURES carries about:

| Country | Jobs |
|---|---|
| Finland | 11.7k |
| Latvia | 4.3k |
| Italy | 4.5k |
| Ireland | 1.8k |
| Denmark | 1.4k |
| Portugal | 1.0k |
| Hungary | 965 |
| Greece | 221 |

Each country's open-data catalogue was searched through our crawler:
- **Poland:** CBOP offers every public job-centre offer through a web service, on signed conditions (`PLANNED_TERMS.CBOP`). Signing is the owner's decision.
- **Latvia:** the employment agency publishes a CC0 daily file, but it's only about 1.4k public-sector vacancies, with employers given as registration numbers. Not worth a scraper while EURES has 4.3k.
- **Finland:** the catalogue (avoindata.fi) answers our crawler with 403, and Työmarkkinatori's robots.txt disallows `/api/`. Needs a look in a browser.
- **Ireland and Slovenia:** robots.txt disallows the catalogue API.
- **Lithuania and Portugal:** robots.txt couldn't be fetched, so we don't read the catalogue.
- **Italy:** only a Sicilian dataset last updated in March 2024.
- **Croatia:** statistics only.
- **Estonia and Denmark:** nothing found.

**Board preflight changed:** a `noindex` on a board's landing or search page no longer keeps the board out. SuccessFactors and Cornerstone mark those pages `noindex` while the job pages themselves are indexable (checked on Arjo and Cornerstone). Each job page's own `noindex` is honoured by the page checks. 51 boards rejected under the old rule were added back from their recorded terms checks.

## Platforms seen on employers' sites (fifth pass, 2026-10-01)

Platforms the employer-site discovery found but we don't scrape, read through our crawler (robots.txt first):
- **Dayforce** (Ceridian; 327 employers seen, many of them public-sector and nonprofit). The older career portals (`usNNN.dayforcehcm.com`) disallow every crawler in robots.txt. The newer job site (`jobs.dayforcehcm.com`) has no robots rules, but the Dayforce website terms (dayforce.com/terms) say: "You will not decompile, reverse engineer, disassemble, reproduce, or unlawfully use any Site or Site Materials", "You will not use any manual or automatic devices to retrieve Site Materials in a manner that circumvents how a Site is structured or intended to be navigated", and "Dayforce prohibits third parties from producing materials which contain links to any Site without the prior written consent of Dayforce". Not built: a permission request is drafted in permission-requests.md. (Its legal help site, dfonlinehelp.dayforcehcm.com, answers our crawler with 403.)
- **JOIN** (join.com; 46 seen). robots.txt allows the job pages and lists a job sitemap, but JOIN's terms forbid accessing "the Services via any automated system", and to "copy, modify, distribute, reproduce ... any information, text, graphics ... obtained from the Services", and "any data mining". Not built.
- **Zoho Recruit** (119 seen). Its career sites (`{company}.zohorecruit.com`) disallow every crawler in robots.txt. Not built.
- **Gem** (25 seen). `jobs.gem.com` has no robots.txt. The only terms found (gem.com/terms) are its customer agreement; the website's own terms for visitors weren't found. Open.
- **Comeet** (36 seen; now part of Spark Hire). robots.txt allows `/jobs/`. Its terms sit in a help-centre collection (help.comeet.com, "terms-policies") whose articles weren't readable yet. Open.

## Non-US platforms (sixth pass, 2026-10-10, the owner's 10M goal)

Each was read through our crawler (robots.txt first). Sizes are host counts in Common Crawl's host graph (Jul–Sep 2026).

**Built**
- **GreetingHR** (Korea; `{sub}.career.greetinghr.com`, or the employer's own domain it redirects to). Each site's home page
  carries its open postings in its page data, and a posting's own page its description. robots.txt allows every page but
  the application forms (`/o/*/apply`); sites whose robots.txt disallows everything are left out by the robots check.
  GreetingHR's only terms are its "integrated terms of use for corporate members" (기업회원 통합 이용약관), a contract with the
  firms that sign up; its prohibited acts are headed "members' obligations" (제24조 회원의 의무). The career pages link only
  the employer's own privacy notice. Talent-pool postings ("인재풀") aren't jobs and are left out. Its sites answered 403
  after ~600 pages read four at a time, so `HOST_PACING_RULES` spaces requests to them a second apart. **On hold:** since that
  burst, its Cloudflare answers our crawler with a challenge page; the site list is commented out until a plain request gets
  through again.
- **HRMDirect** (`{sub}.hrmdirect.com/employment/job-openings.php`; 876 of 1,285 hosts list openings, ~32k requisitions).
  Now run by ClearCompany ("Applicant Tracking System Powered by ClearCompany"); hrmdirect.com itself no longer answers.
  ClearCompany's terms are its "General Terms and Conditions" for "the entity identified on an Order Form (Subscriber)". The
  career sites have no robots.txt, link no terms and say no `noindex`. Sister companies often share one requisition list
  (a parent's brands): each such list is read once and filed under the parent the pages name.

- **Freshteam** (Freshworks; `{sub}.freshteam.com/jobs`; 273 of 809 hosts list openings, ~4.3k jobs). robots.txt allows
  `/jobs` and disallows everything else; the career pages link no terms and say no `noindex`. Freshworks' Terms of Service are
  "entered into by and between Freshworks Inc. ... and the person or entity placing an order for or accessing the Service"
  (the "Customer"), with order forms and subscription terms. A job-ad pool (1,000 postings, 50 distinct titles) is left out.

- **ApplicantStack** (Swipeclock; `{sub}.applicantstack.com/x/openings`; 512 of 845 hosts list openings, ~8.9k jobs), read
  through EmployerSites: each job page (`/x/detail/...`) carries JobPosting markup. robots.txt allows both paths (it disallows
  files, replies and questionnaires). Swipeclock's Terms of Use are its subscription agreement with the "Customer"; nothing in
  them speaks to robots or to visitors of a customer's page, and the career pages link no terms. EmployerSites now waits a
  second only after a page it fetched (not one replayed from the cache) and has two hours a run: before, ~3k pages at a
  second each ran past its five-minute limit, so sites late in the list were never read.

- **d.vinci** (Germany; 44 sites) and **onlyfy** (New Work SE; Germany and Austria; 455 sites, up to 10 jobs each), read through
  EmployerSites: their job pages carry JobPosting markup. d.vinci's job pages link the employer's own imprint and privacy
  pages (d.vinci publishes no terms of use); 30 d.vinci sites whose pages have no markup, or say noindex, are left out.
  onlyfy's pages say "index, follow" and link only the employer's imprint, which the employer-terms check reads.

- **rexx** (Germany; 90 portals, `{sub}.rexx-systems.com/stellenangebote.html`), read through EmployerSites: job pages
  (`/{title}-{lang}-j{id}.html`) carry JobPosting markup and say index, follow. Their paths share no prefix, so an
  EmployerSites line may now give a `~regex` the path must match. robots.txt turns away only named tools (wget,
  python-requests...); intranet portals and five sites whose job pages say noindex are left out.

- **Homerun** (Netherlands and Belgium; 619 sites, ~2.8k jobs). Each career site links its Atom job feed
  (`feed.homerun.co/{slug}`: title, link, whole description, department, place, type, pay indication), which is what we
  read, a second apart (`HOST_PACING_RULES`). homerun.co's robots.txt allows every crawler and the feed host has no rules.
  Homerun's Terms of Service "apply to all Homerun customers", "any legal entity that uses our Services".
- **Recruitee** boards from the host graph: 367 more passed the board checks (~4.6k jobs); six agencies went into
  middlemen.txt.

- **Regional boards we had missed** (2026-10-10): Lever's EU region (`jobs.eu.lever.co`, read from `api.eu.lever.co`;
  robots.txt allows all with Crawl-delay 1) is now read from `eu:slug` lines in lever.txt (63 boards); Teamtailor's North
  America boards (`{slug}.na.teamtailor.com`, `slug.na` lines, 72 boards) were cut to `slug` when the list was read and now
  aren't; Greenhouse's EU boards (`job-boards.eu.greenhouse.io`) were already readable through the same API, and 150 more
  were listed. All came from Common Crawl's URL index; the board finder now writes EU and NA links in these forms.
**Not built**
- **Traffit** (Poland), **Manatal** (careers-page.com) and **umantis** (Switzerland): each began refusing us (403 or 429) at a
  few requests a second across its sites during the survey; Traffit's pages don't name the employer, and many Manatal
  sites are recruitment agencies. umantis is parked with 159 sites (~1.6k jobs) known. `HOST_PACING_RULES` now paces each
  platform EmployerSites reads (ApplicantStack, onlyfy, rexx, d.vinci) across all its sites.
- **ELMO** (Australia): robots.txt allows `/careers/*/jobs` and `/careers/*/job`, but every list and job page says
  `<meta name="robots" content="noindex,nofollow">` (38 boards found in Common Crawl's URL index, 2026-10-10).
- **TalentLink** (Oleeo, `{tenant}.tal.net`, UK and Ireland; 87 tenants in CC-MAIN-2026-34: councils, police forces,
  universities, an NHS trust, banks, Dunnes Stores). Candidate job boards (`/vx/.../candidate/jobboard/vacancy/N/adv/`) are
  allowed with `Crawl-delay: 10`; tenant roots redirect to the ATS login, which robots.txt disallows, and one tenant shows a
  Cloudflare challenge. The boards link no terms, but Oleeo's own terms (oleeo.com/terms-of-use: "This website is owned,
  operated and hosted by Oleeo Ltd") forbid "automated screen capture or screen scraping technologies to obtain
  information of any sort from this site". That most likely means oleeo.com, but the tal.net sites are hosted by Oleeo
  too. Only 9 boards (~400 jobs) could be found while Common Crawl's index answered 504, and the civil-service tenants
  overlap Civil Service Jobs. Parked for the owner (2026-10-10). A scraper draft with tests (tiles, paging, labelled
  posting fields) was written in f5's scratch copy and not committed.
- **Talentsoft / Cegid** (`{client}.talent-soft.com`, France; 29 hosts). No JobPosting markup, and its legal notice
  forbids any reproduction "sans notre accord exprès, préalable et écrit" and collecting the site's information for
  commercial use. Not built.
- **Beisen** (`{client}.zhiye.com`, China; 37 hosts) and **HiringRoom** (`{client}.hiringroom.com`, Latin America; 16):
  their career sites are script-only apps with no job pages to read. Not built.
- **HireHive** and **CATS**: their lists are built by script (CATS shows a browser check).
- **Keka** (India; 887 hosts, ~11k openings). robots.txt allows `/careers` only, but every job page says
  `<meta name="robots" content="noindex">`: like BambooHR, its customers' postings are kept out of search.
- **Gupy** (Brazil; 4,419 hosts). Its candidate terms bind "users in general": "É proibido ... agregar, copiar ou duplicar
  partes do Gupy Recrutamento e Seleção, incluindo oportunidades de trabalho expiradas" (aggregating or copying parts of the
  service, job openings included, is forbidden).
- **Jobylon** (Sweden). `emp.jobylon.com/robots.txt` turns away job aggregators by name (JoobleBot, CareerJet, AdzunaBot,
  JobSearchBot...). Ours isn't named, but the intent is plain.
- **Webcruiter** (Norway): `candidate.webcruiter.com` disallows every crawler.
- **JobAdder** (Australia): `clientapps.jobadder.com` disallows Google's and Bing's crawlers; not used while its wish is unclear.
- **engage** (en-gage.net, Japan): a job board in substance (its search republishes Hello Work's jobs); it would need permission.
- **Airwork** (arwrk.net, Japan) and **LiveHire** (Australia) answer our crawler with 403.
- **HRMOS** (Japan): parked. Its customer terms forbid "acts aimed at collecting information on the service" (本サービス上の
  情報…の収集を目的とする行為); they bind its customers, but its job pages link them.
- **Factorial** (`{company}.factorialhr.com`), **Kenjo** (`{company}.kenjo.io`) and **Bizneo** (bizneohr.com): robots.txt
  disallows every crawler. **BITE** (jobs.b-ite.com) allows crawling and lists its hosted postings in a sitemap, but only
  385 of them, from many employers (2026-10-10): not worth a scraper.
- **JobScore** (careers.jobscore.com, US; ~500 employers and ~1,900 jobs in its sitemap, JobPosting markup, robots `all`).
  Its terms cover "the jobscore.com website": materials are for "personal, non-commercial, and informational purposes",
  and "You may not reproduce, republish, or publicly display ... the materials on the Site for any public or commercial
  purpose". Not built.
- **Sólides Vagas** (vagas.solides.com.br, Brazil; "+65 mil" jobs). robots.txt allows all, but the terms its footer links
  forbid reproducing the content of its platforms "total ou parcialmente" without express authorization. A permission
  request is drafted in permission-requests.md.
- **concludis** (`{client}.concludis.de`, Germany; 18 hosts: DLR, HHLA, Remondis...): job lists say `noindex, nofollow`.
  **Darwinbox** (`{client}.darwinbox.in`, India; 49 hosts: Airtel, Ashok Leyland, Zydus...): the careers page is an
  885-byte script shell. **ReachMee Attract** (`{client}.attract.reachmee.com`, Nordics; 82 hosts): no robots.txt and
  plain job pages without JobPosting markup, ~15 jobs a site; most are Swedish and Norwegian employers whose jobs
  Platsbanken and EURES already carry, so not worth a scraper yet (2026-10-10).
- **Varbi** (Grade Varbi, `{client}.varbi.com`; 159 hosts in Common Crawl's URL index, mostly Swedish municipalities,
  agencies and universities). robots.txt bars only a few named bots, and its terms (grade.com/villkor-grade-varbi) cover
  candidate accounts and forbid using its name or logo without written approval. But its job pages carry no JobPosting
  markup, and the Swedish employers' jobs are already in Platsbanken (Göteborgs Stad 407, Kriminalvården 255, Arvika 27
  against Varbi's 18), so the few Danish, Norwegian and Dutch tenants aren't worth a scraper yet. **Talentio** (Japan,
  open.talentio.com; 289 companies): script-rendered, no job links in its pages. **eRecruiter** (Poland): 12 hosts in the
  index; **InRecruiting** (Italy): none found. Not built (2026-10-10).
- **HERP** (herp.careers, Japan; ~1,070 company pages in Common Crawl's URL index). The job pages carry JobPosting markup
  and robots.txt allows them, but they sit on HERP Career's site, whose job-seeker terms forbid "scraping or crawling" to
  collect its content mechanically (第4条(9): スクレイピング又はクローリング等…コンテンツを機械的に取得する行為) and reusing its job
  information beyond the service's purpose (第11条). Stopped after reading the terms; nothing kept.

## US platforms we had missed (seventh pass, 2026-10-10, the owner's 10M goal)

**Built**
- **HiringThing** (`{company}.hiringthing.com`, and the same sites under partners' domains: `verahr-hiring.com` for car
  dealers, `prismhr-hire.com` for PrismHR's clients, `recruiter-speedqueenlaundry.com`...; ~2,800 customers, ~12 jobs
  each). Every site's robots.txt allows all but `/admin` and names one sitemap index on S3 with a gzipped sitemap per
  customer; job pages carry JobPosting markup naming the employer and link no terms. hiringthing.com itself answers our
  crawler 403, so its Terms of Service were read from the Internet Archive (2025-09-16 capture): rules for customers'
  listings and accounts, and a "Responsibility of Website Visitors" section that only disclaims what customers post;
  nothing about robots or reusing postings. Read by `HiringThingAPI.ts`: the sitemaps once a day, then new job pages one a
  second across the platform (`HOST_PACING_RULES`); a site answering 403 or 429 (a challenge) stops the run and is left
  alone for a week. The S3 sitemap folder is rewritten now and then, and answers 404 while it is.
- **StateJobsNY** (statejobs.ny.gov, New York State's Department of Civil Service; ~1,800 vacancies). No robots.txt
  rules; the pages link only a privacy policy (what the site logs), and the ny.gov portal's disclaimer is about outside
  links. One public table lists every vacancy; each vacancy page is read once, a second apart, and its "How to Apply"
  contacts (a person's name, phone and email) are left out. Agencies are named as they name themselves ("Mental Health,
  Office of" -> "New York State Office of Mental Health").
- **softgarden** (`{customer}.softgarden.io`; German, Austrian and Swiss employers: hospital groups, builders, retailers;
  1,695 sites from Common Crawl's URL index, about half with open jobs, ~9 jobs a site). Each site's robots.txt allows the
  job pages (it closes `/api/`, `/apply/` and the HR pages) and its `sitemap.xml` lists them; job pages carry JobPosting
  markup naming the employer and link no terms. softgarden's Terms of Use are its contract with customers (their ads,
  accounts, billing, data processing) and say nothing about robots or reusing postings. Its legal notice's copyright clause
  ("The content of this website may not be copied ... without written permission") covers softgarden.com and the content
  softgarden owns; the career sites' imprints name the employer (Kraftanlagen Energies & Services SE, ...). Read by
  `SoftgardenAPI.ts` like HiringThing (sitemaps once a day, new job pages one a second across softgarden.io). The pages'
  datePosted is the time of reading (validThrough two years on), so jobs carry no posting date. On 2026-09-29 softgarden
  was set aside because its vacancy lists were noindex, loaded from robots-closed `/api/` and `/rest/`, and its sitemaps
  listed no job pages. On 2026-10-10 the sitemaps list the job pages, and the job pages are indexable (0 of 18 sampled
  across 30 sites carried noindex; each page's own robots meta and X-Robots-Tag are still checked). 9 of the 30 sites'
  vacancy lists (`/de/vacancies`) are still noindex, and those lists are never read.

**Not built**
- **Paycor Recruiting** (recruitingbypaycor.com): robots.txt `Disallow: /`. **Gusto** (jobs.gusto.com): 403 to our crawler.
  **TalentReef** (jobappnetwork.com) and **Fountain** (jobs.fountain.com): robots.txt unreachable to us. **Hirebridge**:
  robots.txt unreachable. **Trakstar Hire**: its sitemap lists one URL, so sites can't be found from it.
- **UK DWP Find a job** (findajob.dwp.gov.uk): robots.txt unreachable to our crawler; would need DWP's permission.
- **McDonald's McHire** (jobs.mchire.com sitemaps list ~90k restaurant postings on www.mchire.com, Paradox): robots.txt
  allows all but `/api/widget/`, but job pages are script shells and our crawler gets an empty 202 (a bot challenge), so
  nothing is readable without working around it. Left out.
- **Kaiser Permanente** (kaiserpermanentejobs.org, Radancy-style, 3.1k job pages): its Terms & Conditions allow the site's
  material "solely for your personal, noncommercial use"; kp.avature.net disallows all. Left out.
- **UPMC** (careers.upmc.com, WordPress): results come from a script API not linked anywhere; no job sitemap. Not built.
- **Czech labour office register** (data.mpsv.cz `volna-mista.json`, daily; MPSV's open-data terms: no copyrighted work,
  no protected database, no personal data): clean, but its 39,821 vacancies are already in EURES (44,432 Czech jobs held
  from EURES on 2026-10-10). Not built; EU public employment services' registers generally reach us through EURES.
- **US states**: 16 state governments' boards are listed (Workday, SuccessFactors, Taleo, PageUp, Cornerstone); most
  others use NEOGOV (robots disallow). Added Kentucky's main Cornerstone site; Texas CAPPS (capps.taleo.net) answers
  "Career Section Unavailable" for every section. Health systems: of 27 large ones checked, all reachable boards were
  listed already; Henry Ford, MaineHealth, Memorial Hermann, Dignity, Atrium, Boston and Dallas children's hospitals have
  robots.txt unreachable to us; Penn Medicine, Yale New Haven and MultiCare answer 403.
- **SilkRoad** (`jobs.silkroad.com/{Company}/{Board}/jobs/{id}`; ~100 boards in CC-MAIN-2026-34): robots.txt allows the job
  pages with `Crawl-delay: 10`, and job pages carry JobPosting markup and link no terms. Not built yet: at one page every
  10 s on one host, a few thousand jobs take most of a day; a candidate for later. **Held for the owner (2026-10-10,
  job-finder-super-49 [15a740]):** SilkRoad Technology now trades as Rival (silkroadtechnology.com redirects to
  rival-hr.com), and Rival's Terms of Service (updated 2026-07-09) license Content "solely for purposes of using the
  Services" and prohibit its "use, reproduction, modification, distribution or storage ... for other than purposes of using
  the Services" and any commercial use. They define the Services as rival-hr.com and what is offered on it, so whether they
  cover the customers' boards on jobs.silkroad.com is unclear; under the clean-sources rule that's the owner's call (or
  Rival's permission), not ours. The Avature sites whose terms bar reproduction were left out the same way.
