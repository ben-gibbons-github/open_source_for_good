# Notes for coding agents (Open Source for Good)

This project was copied from `../volunteering_for_good` (itself copied from Job Search for Good, `../job_finder_super`) on 2026-12-17 (the owner's goal: "a new sister folder just like
volunteer_for_good called open_source_for_good that uses the same basic framework"). The job finder's CLAUDE.md rules about its daemon, go green, rubric pipeline and Haiku checks belong to
THAT project and are not in force here; read [OPEN_SOURCE.md](OPEN_SOURCE.md) for what carries over.

- **Ports:** the server is 4200 and the client 3210. Never use 4000 / 3010 (job finder) or 4100 / 3110 (volunteering) and never kill processes on them.
- **Crawler identity:** `OpenSourceForGoodBot` (`server/src/scraping/core/httpCache/ScraperIdentity.ts`). Never send a browser User-Agent and never reuse a sister's name or address.
  `OPEN_SOURCE_SITE_URL` must be the portal's real address before any scrape; `GitHubProjects` refuses to run on the placeholder.
- **Scraping policy ([ScrapingPolicy.md](ScrapingPolicy.md)):** never scrape a source whose terms forbid it. The default source is `GitHubProjects` (`SCRAPE_ONLY_COMPONENTS`): GitHub's official REST
  search API only, never github.com pages, through `scraperFetch`, obeying the API's rate-limit headers. **Its terms entry records GitHub's Terms of Service, read 2026-12-17 and allowed** (section H: no abuse, no shared tokens, no selling users' personal data to recruiters or job boards).
  The owner confirmed on 2026-12-17 that it fits (projects, not users). The only remaining gate is `OPEN_SOURCE_SITE_URL` (OPEN_SOURCE.md, Open 2). New sources need a `SourceTerms.ts` entry and a place in `core/SourceCompliance.ts`.
- **Personal data:** the unit is the project: no issue, issue author, commenter or assignee is read, and e-mail addresses and @mentions are stripped from a description (`textExcerpt`, `mapRepo` in `GitHubProjectsAPI.ts`; tested). Keep it that way.
- **Secrets:** never commit `.env` files, API keys or tokens (`.gitignore` covers them). `OPEN_SOURCE_GITHUB_TOKEN`, if used, lives only in `server/.env`. No keys were copied from any sister.
- **Tests:** `cd server && npx vitest run` is green for what this portal uses; `server/vitest.config.ts` lists the excluded job-finder-only files and why.
- **Do not run the job finder's python pipeline from here.** `python/` and `agent/workflows/` are copied for reference only.
