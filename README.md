# Open Source for Good

A portal for finding open source issues that welcome new contributors: open, unassigned issues that maintainers have labelled `good first issue` or `help wanted`.
It is a sister project of **Job Search for Good** (`../job_finder_super`) and **Volunteering for Good** (`../volunteering_for_good`) and uses their framework: a polite,
policy-bound crawler, a search index and API, ranking, and a React client. What it searches is different: issues, read through GitHub's official REST search API.

- **Start here:** [OPEN_SOURCE.md](OPEN_SOURCE.md): what was copied, what is new, what is kept and not kept, how it was verified, what is still open.
- **Scraping rules:** [ScrapingPolicy.md](ScrapingPolicy.md) and [ScraperCompliance.md](ScraperCompliance.md).
- **Agent notes:** [CLAUDE.md](CLAUDE.md).

## Run it

```bash
npm install && npm install --prefix server && npm install --prefix client
npm run dev          # server on http://localhost:4200, client on http://localhost:3210 (the sisters keep 4000 / 3010 and 4100 / 3110)
```

Set `OPEN_SOURCE_SITE_URL` (the portal's real address) before any scrape: the crawler's User-Agent links to it, and the source refuses to run while it is the `.example`
placeholder. Optionally set `OPEN_SOURCE_GITHUB_TOKEN` (raises GitHub's search limit; keep it in `server/.env`, which is git-ignored). **Read GitHub's API terms first** (OPEN_SOURCE.md, Open 1).

```bash
cd server && npx tsc --noEmit -p . && npx vitest run     # type-check and tests
cd client && npx tsc -p tsconfig.app.json --noEmit && npx vite build
```
