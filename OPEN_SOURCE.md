# Open Source for Good: what this is, what was copied, what is open

Created 2026-12-17 as a sister of `../job_finder_super` (Job Search for Good) and `../volunteering_for_good`, built on the same framework as the latter
(the owner's goal: "a new sister folder just like volunteer_for_good called open_source_for_good that uses the same basic framework"). It was made by copying
`volunteering_for_good` (itself a trimmed copy of the job finder) and swapping its source and wording. No data, caches, databases, secrets, API keys, `.env`
files or node_modules content were copied (node_modules is an APFS clone, installed state only).

## What an opportunity is here

A **git project that welcomes newcomers** (changed 2026-12-17 from individual issues): a public GitHub repository with at least one open issue labelled `good first issue` or `help wanted`
(found with the repository-search qualifiers `good-first-issues:>=1` and `help-wanted-issues:>=1`), not archived, not a fork, with a minimum of stars (default 10) and pushed to in the last 180 days.
The project (`owner/repo`) is both the employer and the listing; the language, licence and topics are tags. Individual issues are not read or listed: a visitor follows the link to the project.

It flows through the job finder's own pipeline as a record of type `Open source` (title = the repository name, company = `owner/repo`, link to the repository, posted = last push), so the search index, ranking,
de-duplication and client work unchanged.

## What is new compared with volunteering_for_good

| Piece | Where |
|---|---|
| The source: GitHub's official REST search API | `server/src/scraping/opensource/GitHubProjectsAPI.ts`, `GitHubProjects.ts` (+ 7 tests) |
| Only that source runs by default | `SCRAPE_ONLY_COMPONENTS` defaults to `GitHubProjects` (`core/main/scrapeComponentConfig.ts`) |
| Registered, licensed-API treatment, terms entry (PENDING, see Open 1) | `core/main/ScrapeJobMain.ts`, `core/SourceCompliance.ts` (`LICENSED_SOURCES`), `core/terms/SourceTerms.ts` |
| Own crawler identity, own address | `OpenSourceForGoodBot`; `OPEN_SOURCE_SITE_URL`; `.example` placeholder; the source refuses to run on the placeholder |
| Own ports | server 4200, client 3210 (job finder 4000 / 3010, volunteering 4100 / 3110) |
| Client wording | brand, sidebar, table headers, subtitle |

Settings (all optional): `OPEN_SOURCE_GITHUB_TOKEN` (raises the search limit from 10 to 30 requests a minute; never commit it), `OPEN_SOURCE_QUALIFIERS` (default `good-first-issues,help-wanted-issues`), `OPEN_SOURCE_MIN_STARS` (default 10), `OPEN_SOURCE_LANGUAGES`,
`OPEN_SOURCE_PAGES_PER_QUERY` (default 2, the API serves at most 1,000 results a query), `OPEN_SOURCE_PACE_MS`, `GITHUB_API_BASE` (tests).

## What is kept, and what is not

Kept: the repository's name and link, its description (a trimmed excerpt of 600 characters), language, topics, licence, star count and last push date. **Not kept:** issues, who opened or commented on them,
assignees, e-mail addresses and @mentions (stripped from the description), links and code blocks in the text. The pipeline reads no individual's data.

## Main mechanisms copied

Same as volunteering_for_good: crawler and compliance (`scraping/core`: `scraperFetch`, robots.txt, the HTTP cache, `BLOCKED_SOURCES`, rate limiting per host), ingest and
de-duplication, the SQLite search index and `GET /api/search`, location and ranking, reports, and the React client. See `README.md`.

## Left behind

Same as volunteering_for_good: the job finder's data, scoring pipeline (`python/`, `agent/workflows/`, rubric documents are reference only) and job-board scrapers (copied, switched
off). Tests excluded in `server/vitest.config.ts` (34 files, each listed) need data this project does not have. Known start-up noise from the score machinery ("ScoringVersions ... FAILING",
"no table ai_batch_items") is harmless here.

## Verified on 2026-12-17

- `tsc` clean for server and client; client `vite build` passes; server tests: 195 files, 1,108 tests pass.
- **End to end:** the server ran against a local stand-in for GitHub's API (`GITHUB_API_BASE`); it read robots.txt then the search endpoint as `OpenSourceForGoodBot`, stored 2 issues,
  dropped a pull request, and `GET /api/search` returned the 2 issues with the repository as organisation and type `Open source`. No request went to the real GitHub.
- The source refuses to run on the placeholder address (tested).

## Open (decisions and work that need the owner)

1. **GitHub's terms (read 2026-12-17; owner confirmed it is fine).** The owner pasted the Terms of Service (effective 2026-04-27); the relevant clauses are now in the `GitHubProjects` terms entry: H (API: no abuse, no shared tokens,
   no selling users' personal information to recruiters or job boards), D.8 (public content lawfully accessible), D.9 (AI-training reciprocity; not applicable). Our use is inside them (issues and repos, not users); the owner confirmed on 2026-12-17. Older text follows:
   GitHub's Terms of Service (API Terms) page renders only in a browser, so I have not recorded its exact
   clauses on automated use or on showing issue text. Read them before the first real scrape (`core/terms/SourceTerms.ts`, `GitHubProjects`). The source keeps to the minimum meanwhile.
2. **The portal's real address**, so `OPEN_SOURCE_SITE_URL` can be set and the crawler's User-Agent can link to a page that explains it. `client/src/SitePages.tsx` still carries the job finder's wording.
3. **More sources.** GitLab, Codeberg (Gitea) and Forgejo have public APIs with the same shape; "Up For Grabs" is an open list of projects (check its licence). Each needs its own terms entry.
4. **Project quality.** The job finder grades employers; here a project's health (recent commits, response time to issues, a CONTRIBUTING file, a code of conduct, licence) would be the grading signal.
   Nothing here applies the rubric yet (`python/` is reference only).
5. **Open-source-specific search.** The data model has a type and tags only. Filters worth adding: language, difficulty label, project size, "issue answered within a week", licence.
6. **Licence, deploy, backups.** `LICENSE` and the `Dockerfile` are copied as they were; no deploy target and no backup job yet.
