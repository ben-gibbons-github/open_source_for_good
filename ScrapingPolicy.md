# Scraping policy

Job Search for Good lists as many jobs as it can, but only ones we're allowed to list. When the two conflict, being allowed wins, whatever the cost in jobs. This file is the standing rule for every scraper, now and later. [ScraperCompliance.md](ScraperCompliance.md) records the source-by-source review behind it.

## The rules

1. **Only three kinds of sources.**
   - Employers' own career sites, including ones hosted on an ATS such as Workday or Greenhouse.
   - Public employment services and open government data whose terms allow reuse.
   - Job boards and aggregators that offer their listings for reuse, through an API or feed whose terms our use meets, or that have given us written permission.
2. **Never use a source whose terms forbid scraping, copying or republishing its listings.** Keep the code, but block the source (see below).
3. **A job board needs its permission even when its terms say nothing.** Boards invest in collecting their listings, and copying them can infringe database rights (EU, UK) or their copyright. An RSS feed is published for reading, not for republishing, unless the board says otherwise (as Jobicy does).
4. **Say who we are.** Every request carries `JobSearchForGoodBot/1.0 (+https://jobsearchforgood.com/sources)`. We never send a browser's User-Agent. `scraperFetch` sets the header itself and ignores browser-like values. `SourceCompliance.test.ts` fails if a browser string appears anywhere in `server/src`.
5. **Obey robots.txt**, including `Crawl-delay` and `Content-Signal`. `RobotsPolicy.ts` reads the rules, and `scraperFetch` spaces requests to each site accordingly. A path whose Content-Signal says `search=no` is refused like a Disallow. `ai-input=no` keeps the site's text out of our AI prompts.
6. **Honour rate rules in terms**, not only in robots.txt:
   - ADP: no faster than a person could browse (`HOST_PACING_RULES`).
   - Adzuna: 250 calls a day, 1,000 a week and 2,500 a month (`ApiCallLedger`).
   - Remotive: at most 4 fetches a day.
   - Jobicy: at most one fetch an hour.
7. **No getting around defences.** No logging in, no solving or dodging bot checks (Cloudflare, CAPTCHAs), no rotating identities to beat rate limits, and no search keys lifted from a site's JavaScript. A token a page gives every visitor, as a browser session would receive it (BrassRing, Cornerstone), is fine.
8. **Credit sources the way they ask.**
   - Each job tile shows its source next to the posted date and links back ([client/src/sourceCredits.ts](client/src/sourceCredits.ts)).
   - The Sources page (`/sources`) lists every source with its credit and terms.
   - Never add Google Jobs markup (JobPosting JSON-LD) for Himalayas or Remotive jobs: their terms forbid feeding Google Jobs.
9. **No personal contact details.** Recruiters' email addresses and phone numbers are replaced with "[see original listing]" when jobs are saved and when they're shown (`ContactDetails.ts`).
10. **Keep listings current where a source requires it.** Sources listed in `UNLIST_WHEN_UNSEEN_MS` have jobs deleted soon after the source stops listing them. Hello Work, if it's ever re-enabled, gets three days.
11. **Honour removal requests within 2 business days.** The Contact page (`/contact`) tells employers and boards how to reach us, and the Sources page promises the 2 days. For an employer, add an `EMPLOYER_BLOCKS` entry with kind `request` (see "Page signals and employers' terms").
12. **Honour each job page's own signals.** A page whose robots meta tag or `X-Robots-Tag` says `noindex` (or `none`), or whose site's robots.txt says `search=no`, keeps its job out. This applies to every source except the licensed ones (see below).
13. **Honour employers' own terms.** If the terms an employer's job pages link forbid bots, limit the site to personal, non-commercial use, or require permission to reproduce its content, leave that employer out.
14. **Show full descriptions only where they're offered.** That means licensed sources, and pages carrying JobPosting structured data (the employer offering the posting to job search engines). Everywhere else the browser gets a 300-character excerpt and a link to the full posting. `nosnippet` means no text at all, and `max-snippet` caps it. Search, matching and scoring still use the whole text on the server.

## How a source is blocked

`BLOCKED_SOURCES` in [server/src/scraping/core/SourceCompliance.ts](server/src/scraping/core/SourceCompliance.ts) is the one list. For a component on it:
- It never scrapes. No environment variable turns it back on.
- Its stored jobs aren't loaded.
- At startup, `SourcePurge.ts` deletes its stored jobs, search-index rows, cached pages and old JSON cache files.
- The jobs database refuses to save its jobs.
- Its scraper files start with a `// DISABLED` note giving the reason and a link to the rule. `SourceCompliance.test.ts` checks that the note is there.
- The Sources page lists it under "Sources we don't use".

To block another source:
1. Add it to `BLOCKED_SOURCES` with the reason and a link to the rule.
2. Add the `// DISABLED` note to its files.
3. Restart the server; the purge removes its data.

`PARTIAL_PURGE_RULES` removes the parts of a kept source we may not keep. Right now that's BNE's partner-board offers and the few Jooble descriptions read from jooble.org pages.

**Only take a source off the list** with its written permission, or once its terms change. Record the permission (date, who, what it covers) in the table below.

### Paused sources

`PAUSED_SOURCES` holds sources whose terms may reach our use, but not clearly. A paused source:
- isn't scraped;
- has its stored jobs hidden from search, but kept (the purge skips it);
- carries a `// PAUSED` note in its scraper file stating the open question.

When the answer comes (from the vendor or a lawyer):
- **Yes:** delete the entry; its jobs reappear at the next restart.
- **No:** move it to `BLOCKED_SOURCES`; the purge then deletes its data.

## Page signals and employers' terms

Rules 12 to 14 are carried out by [server/src/scraping/core/pageSignals/](server/src/scraping/core/pageSignals/).

**What gets checked.** The server reads the page each job links to, the way a search engine would (`PageSignalsCheck.ts`, started at boot):
- Every source except the licensed ones is checked. `LICENSED_SOURCES` in `SourceCompliance.ts` lists the open-data and public-sector licences and the partner APIs. Their terms govern our use, and the partners' links are tracked redirects that a check would count as clicks.
- It walks every stored job once a day, reading pages it hasn't read or last read a month ago.
- It sends one request at a time per site, at least a second apart, plus any Crawl-delay.
- It reads a page to the end of its `<head>` (where robots tags live), plus a little more to look for JobPosting markup.
- It runs quietly and logs totals every 10 minutes. `PAGE_SIGNALS_CHECK=false` in `server/.env` turns it off.
- A 403 counts as that page refusing us. It doesn't pause the whole host.

**What each finding does:**
- **`noindex` or `search=no`:** the job is deleted from the jobs DB and the search index, and the jobs DB refuses to save it again for 60 days. After that its page is read again.
- **robots.txt disallows the job page:** we can't read it. A Disallow isn't a noindex (search engines treat them differently), so the job stays, with an excerpt only.
- **404 or 410:** recorded as gone. The stale-job rules still apply.
- **JobPosting markup on a job whose list gave no description:** many job lists carry only a stub (Workday's gives its
  requisition ID; JazzHR, ADP, Taleo and SuccessFactors give nothing). When the page offers the posting to search engines
  as JobPosting markup, and the markup's title matches the job's, its description replaces the stub, or a teaser the list cut
  off with "..." (iCIMS, Phenom) (2026-10-06). That is the
  same reading a search engine does, with no extra request, and the markup is also what lets the whole text be shown
  (rule 14). The job keeps it when its list brings only the stub again, and pay is read from it. Pages read with markup before
  this began are read once more for it.
- **Employers' terms, on the employer career-site platforms (`EMPLOYER_SITE_SOURCES`):** once per employer (and again every 90 days), the job page is read in full and the terms and legal-notice links in it are fetched. Privacy pages, third parties' terms (Google, LinkedIn, Vimeo and similar) and vendor contracts reviewed in `SourceTerms.ts` are skipped. `EmployerTerms.ts` then classifies each clause:
  - `bots`: no robots, scrapers or automated access. **Left out.**
  - `non-commercial`: personal, non-commercial use only. **Left out.**
  - `reproduction`: copying or republishing needs permission. **Left out.**
  - `reproduction-beyond-law`: permission is needed only for uses beyond what copyright law allows. This is the common German and Swiss imprint wording ("außerhalb der Grenzen des Urheberrechtes"). **Kept** (verdict `within-law`), by the site owner's decision of 2026-09-28. The wording restates the law and forbids nothing it allows, and an employer without it has the same copyright. With excerpts (rule 14), what we show stays within what the notice allows.

  An employer left out loses all its jobs, and they aren't saved again. Each verdict keeps the clause it rests on.

**Commands (in `server/`):**
- `npm run pageSignals -- report` lists the employers left out, and those kept whose wording only restates copyright law, with each quoted clause.
- `npm run pageSignals -- page <url>` shows what one job page says.

**Correcting it by hand.** Clauses are found by pattern, so read the report now and then:
- To keep an employer the check misread, add it to `EMPLOYER_TERMS_OVERRIDES` with the reason.
- To leave an employer out by hand, or at its request, add it to `EMPLOYER_BLOCKS` (matched by its job pages' hosts). The startup purge removes its jobs.

## Terms on record

[server/src/scraping/core/terms/SourceTerms.ts](server/src/scraping/core/terms/SourceTerms.ts) maps every source to the terms documents that govern it. Each entry records what we found, quoting the deciding clause, and the conditions we keep to. Snapshots of each document's text are in [server/terms/](server/terms/), with their hashes in `manifest.json`.

- `npm test` checks the record is complete:
  - every source has an entry (except blocked job boards with no written rule);
  - blocked and paused sources agree with `SourceCompliance.ts`;
  - every document has an intact snapshot.
- `npm run terms:check` (in `server/`) downloads every document again and fails if one changed, printing the lines that changed. It uses our crawler's identity, robots.txt and pacing. Run it monthly, and before re-enabling or adding a source. It reports but doesn't fail on passing trouble: the Internet Archive being slow, rate limits, server errors.
- When a document changes:
  1. Read what changed.
  2. Update the finding (and `SourceCompliance.ts` if our use is affected).
  3. Run `npm run terms:update -- <id>` to save the new snapshot.
- Some sites turn our crawler away (Oracle, SAP, Jooble, Personio, Paylocity). Their documents are read from the Internet Archive's latest copy (`viaArchive`).
- Documents that only render in a browser are marked `manualReason` and must be read by hand at each review: Breezy, USAJOBS API terms, France Travail's reuse licence, SchoolSpring, MyCareersFuture.

**Limits of the record.**
- It covers each platform's terms. Employers' own terms are checked automatically, employer by employer (see "Page signals and employers' terms"), and aren't snapshotted.
- A career page that only renders its footer in a browser (Ashby, for one) shows our crawler no terms links. We can only honour terms a crawler can see.

## Adding a new source

1. Read its terms of use, and its API or feed terms if it has them. Quote the clause that allows or forbids our use.
2. Check robots.txt for the pages the scraper needs.
3. If it's a job board, confirm it offers its listings for reuse, or get written permission first.
4. Note what credit, link-back, rate limits and freshness its terms require. Build them in:
   - a credit entry in `sourceCredits.ts`;
   - pacing or a call ledger;
   - an `UNLIST_WHEN_UNSEEN_MS` entry.
5. Record the source and its terms in ScraperCompliance.md.

## Employer research

The employer AI reads search results from approved search APIs (Parallel; see the search-provider notes), never pages we
fetch ourselves from the sites those results come from.

- **Snippets, by the owner's call (2026-10-03).** "It's fine if we use the snippets in our search as long as we're not
  scraping the original pages even if those original pages have terms of service that block our use." A site's robots.txt
  `Content-Signal: ai-input=no` (or `search=no`) still keeps its pages out of prompts, as before.
- **Our own words, linking back.** The condition on using snippets: summaries never quote a source. The prompt asks for
  the model's own words (`scorecard.OWN_WORDS`), and every new answer is checked before it's published: a summary sentence
  sharing 12 or more words in a row with an evidence item is written again in other words, or dropped
  (`claim_check.copying`, `ai_batch.apply_own_words`, logged to `claim_checks/own_words.jsonl`). Every summary sentence
  cites its source, and the page links each citation to the source's own page.
- **Short excerpts in the citations drawer, by the owner's call (2026-10-05).** The scorecard shows, under "Citations (N)"
  on each answered category, each cited source's site and link, the date the page states, the day the research ran, the
  search that found it, and a short excerpt of the search result's text: at most 500 characters (300 until the owner asked
  for "moderately" longer citations, 2026-10-05), cut at a word
  (`CompanyScorecard.EXCERPT_CHARS`), as a search engine shows one. The owner chose this over full excerpts, excerpts
  only from sites whose terms allow reuse, and links alone. It replaces "our pages show a source's title and link, never
  its text" for the drawer only. Summaries still never quote a source, and a page whose site says `search=no` never
  reaches the evidence at all. Since 8.38.0 (the owner's ask: "the exact block of text used to derive the medal") the
  excerpt is the passage the answer rests on, within the same 500 characters: the claim checker's quote of it, kept only
  when the search result says it word for word, or the passage the server matches to the answer.
- **The switch: `RESEARCH_SITE_RULES`** (server/.env; off). On, research uses a page only when (python/research_sites.py,
  server/src/searching/scorecard/ResearchSites.ts):
  - its site's robots.txt lets our crawler fetch it, and blocks no AI crawler it names from it (GPTBot, ClaudeBot,
    Google-Extended and others: `AI_CRAWLERS`);
  - its site is allowed in `server/data/research-sites.json` (reviewed decisions, each with the clause it rests on) or
    the automatic check's file (`server/cache/research_sites_auto.json`), which blocks on a terms clause forbidding bots
    or data mining, limiting use to personal or non-commercial use, requiring permission to copy, or forbidding AI use;
    sites it clears or can't read wait for Claude's review (the owner's choice: no model reader);
  - and published answers drop the citations of blocked sites (the scorecard counts them as no source; summaries lose
    sentences resting only on them), restoring them if a block is lifted.
  Before turning it on, the automatic check must have run over the sites research uses and the pending ones must have
  been reviewed: until a site is decided, its pages are left out.

## Finding more employers

To find employers' career sites, use sources that allow reuse and whose robots.txt lets us fetch them:
- **Government open data that lists organisations' websites:**
  - the Charity Commission register (England and Wales; Open Government Licence);
  - IPEDS (US colleges; public domain);
  - HRSA's health center sites (US community health centers; public domain);
  - NCES's Common Core of Data (US school districts; public domain);
  - IRS Form 990 e-file data (US nonprofits; public domain);
  - the Canada Revenue Agency's list of charities (T3010 returns; Open Government Licence – Canada). We use only the identification, web address and staff-count files, never the directors file.
  - the Scottish Charity Register (OSCR; Open Government Licence v3). Its download terms: no direct marketing; no list presented as the Scottish Charity Register; and the credit "© Crown Copyright and database right 2026. Contains information from the Scottish Charity Register supplied by the Office of the Scottish Charity Regulator and licensed under the Open Government Licence v.3.0." We keep only names, websites, staff numbers, income and purposes, never trustees' details.
  - the EU Transparency Register (European Commission; reuse authorised under Commission Decision 2011/833/EU, with acknowledgement). We keep organisations' names, websites, categories and countries, never addresses or phone numbers.
  - New Zealand's Charities Register (Charities Services open data; Creative Commons Attribution 3.0 New Zealand, Crown copyright). We keep names, websites, sectors and staff counts, never officers' details.
  - US federal award data.
- **Common Crawl's URL index and Wikidata** (see below).
- **The employers' own websites.**

Never mine a blocked source for leads, including the jobs we once stored from it. Don't use partner APIs' listings for leads either; their terms cover showing jobs, nothing else.

**Common Crawl's index and Wikidata's query service** (the site owner agreed, 2026-09-28). Their robots.txt files turn crawlers away:
- index.commoncrawl.org says `Disallow: /`, apart from a few static pages;
- query.wikidata.org says `Disallow: /sparql`.

Both are documented APIs built for programs, though. So they're listed as documented APIs in `RobotsPolicy.ts`'s exempt prefixes, with their terms in `DISCOVERY_TERMS` (`terms/SourceTerms.ts`, snapshotted like the rest). Query them only through `scraperFetch`, so each query carries our User-Agent, and only one query at a time. `HOST_PACING_RULES` spaces them 3 seconds apart (Common Crawl) and 5 seconds apart (Wikidata).

Before this was agreed, earlier discovery rounds queried both without a robots check.

**How a found board is added:**
1. Fetch employer sites through `scraperFetch`, so they get our User-Agent, robots.txt and Crawl-delay. Follow redirects one hop at a time, so every site's robots.txt is checked.
2. Keep only the non-personal fields from any dataset: organisation, website, size. Registers and filings also list people's names, emails, phone numbers and pay. Never keep those, and delete the raw downloads once the fields are extracted.
3. Check each new board through the endpoint its scraper reads, and keep it only if it has open jobs.
4. Preflight each board before adding it. Read its landing page as the page checks would: leave it out if its site says `search=no`, or if the terms it links forbid bots or reuse. A `noindex` on the landing page is only recorded. Many platforms mark their search and landing pages `noindex` while the job pages stay indexable: Arjo's SuccessFactors site and Cornerstone's, checked 2026-09-28. The page checks honour each job page's own `noindex`.
5. Leave out internal, preview and test boards (`-internal`, `-review`, `...uat`), and boards whose employer can't be named.
6. Append the board to `server/data/ats-discovery/<platform>.txt` (kept in git), under a comment saying where it came from. Never add boards for blocked platforms.

Example, 2026-09-28, climate employers after ClimateBase was blocked:
1. Listed 3,463 organisations from open data: 2,664 with climate industries or products in Wikidata, and 799 companies with climate-related SBIR/STTR awards since 2018.
2. Visited their sites and recorded which job platform each one links to.
3. Checked each new board through the endpoint its scraper uses, and kept those with open jobs.

## Current status (checked 2026-09-28)

**Kept, with conditions**

| Source | Conditions we meet |
|---|---|
| Employer career sites (Workday, Oracle, SuccessFactors, Taleo, iCIMS, Greenhouse, Lever, Ashby, Workable, Paylocity, ADP, Breezy, Recruitee, Personio, Teamtailor, Phenom, Eightfold, Avature, Jobvite, PageUp, BrassRing, Cornerstone, JazzHR, CareerPlug, ApplicantPro, symplr, HealthcareSource, AppliTrack, Pinpoint) | robots.txt and Crawl-delay; ADP at human pace; "Employer site" link to the posting; each job page's noindex and Content-Signal; each employer's own terms; excerpts unless the page offers the full text. The vendors' terms bind their customers, or cover only the vendor's own site; the career pages link none of them (see `SourceTerms.ts`) |
| EURES | Credit to EURES / European Labour Authority. Since 2026-09-28 it also brings in Germany (~660k) and Switzerland (~43k): their own services are blocked by their terms, and they publish their vacancies through EURES |
| Platsbanken, Taiwan Jobs, Teaching Vacancies, USAJobs, France Travail | Open data or official APIs, credited; Teaching Vacancies gets a Referer |
| CalCareers, NYC Jobs, EdJoin, BNE Chile (own and public-sector offers only) | Public-sector boards, credited; no terms against reuse found. EdJoin, BNE and NYC Jobs pages get the page checks too |
| NAV (Norway), built and waiting for NAV's token | NAV's API terms, met by a live feed sync (`NavFeedSync.ts`): an ad NAV closes is deleted as soon as the feed shows it (checked every 2 minutes), and a changed ad is fetched again. Apply links go straight to the application the ad names. Contact lists aren't kept. If the feed can't be read for a day, every NAV ad is taken down. We never read arbeidsplassen.no's pages, since its terms forbid robots |
| Jooble (API only), Adzuna, Reed | Partner API keys; "Jobs by Adzuna" badge; Adzuna call ledger |
| Himalayas, Remotive, Remote OK, Jobicy, Arbeitnow, Get on Board | Public APIs or feeds that invite reuse, with link back and credit |

**Paused for now:** none.

**Decided 2026-09-28**
- **SmartRecruiters:** blocked. Its candidate terms forbid "automatic means to access content or data from other users", and its API admits only LinkedIn's bot.
- **iCIMS:** allowed. Its portals' robots.txt invites crawlers to the job pages, and the portals link no iCIMS terms.
- **ApplicantPro:** allowed. Its only scraping clause is in the terms for employers and protects the résumé database.
- **BambooHR:** blocked. Every careers page it serves, the job list and each job alike, carries `<meta name="robots" content="noindex">`: it asks search engines to keep its customers' job pages out of search. That was 39.7k jobs from 5.4k employers.
- **Employers left out by hand** (`EMPLOYER_BLOCKS`, from the sample of 378 job pages):
  - Their terms forbid bots or scraping: Oracle's own jobs (Oracle.com terms), CenterPoint Energy, Halliburton, XPO, McCormick, Consumers Energy, Bloomberg, Asana and Airbnb.
  - Personal, non-commercial use only: New York Life and Datadog.
  - Reproduction needs permission: 360 Treasury Systems and Aily Labs.
  - Additiv was proposed too, but its imprint asks permission only "outside the scope of the copyright law", so it's kept like the rest of that wording.
  - The same goes for the English "Unless expressly permitted by law" wording, often with "(§ 44a et seq. of the copyright law)". The terms check first read it as a ban and left out ACCURE Battery Intelligence and AIXEMTEC. It was fixed the same day, and those verdicts are re-read when the server next starts.
  - The page checks find the rest.
- **Pinpoint:** allowed. Its boards publish their postings as JSON (`/postings.json`), which robots.txt allows. Its acceptable-use policy binds its customers.
- **Jobtrain:** allowed, but deferred. It's clean, but the scans found only 7 employers using it.
- **Civil Service Jobs (UK):** not used. Its pages sit behind a bot check and say `noindex`. We're asking the Cabinet Office for a feed (permission-requests.md).
- **PeopleAdmin (PowerSchool):** not used. Its sites' robots.txt disallows every crawler but a few named ones. We're asking PowerSchool to allow ours.
- **NAV (Norway):** allowed through its feed API, whose terms let anyone republish the ads. The site's own terms forbid robots, so we use only the API. It needs a token NAV issues on registration; the public token is for experiments.
- **CareerOneStop (US):** licence accepted at registration; waiting for the key and for NLx to approve the Jobs API. The licence's conditions are in `PLANNED_TERMS` (`SourceTerms.ts`): no modification, credit to the Department of Labor, Minnesota DEED and NLx on every page, no stored geocodes.
- **Hello Work:** blocked by the owner's choice. Its reposting rules require publishing the operator's business name, address and phone number, and naming the operator where its jobs are listed. Its 1.15M stored jobs are purged. The conditions for any future return are in `SourceTerms.ts`.

**Blocked:** see `BLOCKED_SOURCES` for the full list with reasons. In short:
- **Conditions we've chosen not to meet:** Hello Work.
- **Terms forbid it:** Arbeitsagentur, Job Bank, SchoolSpring, K12JobSpot, APEC, Idealist (four scrapers), NHS Jobs, MyCareersFuture, Job-Room, Hireology (its job pages link terms forbidding republication), Hacker News "Who is hiring" (Y Combinator's terms forbid scraping and distributing HN content), Rippling (its User Terms forbid extracting data "as part of any data aggregation service"), SmartRecruiters (candidate terms forbid automatic access to others' content; its postings API admits only LinkedIn's bot).
- **robots.txt rules it out:** UKG, Workforce Australia, LinkedIn.
- **Pages ask not to be indexed:** BambooHR.
- **API terms not met:** Careerjet (live-search only), The Muse (needs a registered app), JSearch and TheirStack (resold data).
- **Job boards without permission:** ClimateBase, Built In, BioSpace, PharmiWeb, HealthECareers, the charity, impact and arts boards, We Work Remotely, Remote.co, Dynamite Jobs, Working Nomads, terra.do (the ATS scrapers' old fallback), the YM Careers healthcare boards, and the Indeed and Craigslist feeds.

**Permissions granted:** none yet.

## Open items for the site owner

- **Contact email.** Set `SITE_CONTACT_EMAIL` in `server/.env` so employers and boards can ask for removals (the Sources page promises action within 2 business days).
- **Adzuna's logo.** Its terms ask for the Adzuna logo in the "Jobs by Adzuna" credit; the tile shows the words at the required size.
- **Reed's API terms.** They were agreed at sign-up and aren't public; check they allow showing jobs this way.
- **SmartRecruiters:** only with its written permission, for example by joining its job distribution program.
- **Permission requests.** Candidates:
  - Careerjet, for storing results in advance;
  - Bundesagentur für Arbeit (cooperation programme), SECO (Job-Room), Workforce Singapore (MyCareersFuture) and NHS Jobs;
  - PowerSchool and Frontline, for school jobs;
  - Idealist, APEC, and any job board above worth having back.

  Template:

  > Subject: Permission to list your jobs on Job Search for Good
  >
  > Hello, I run jobsearchforgood.com, a free job search that ranks employers by their social impact. I'd like to include your job listings, each credited to you and linking back to the original posting on your site. We'd refresh them [daily], identify our crawler as JobSearchForGoodBot, and follow any rate limits you set. Could you let me know whether that's allowed, and on what terms? If you offer a feed or API for partners, I'd be glad to use it instead. Thank you, [name], [contact].
