import { EMPLOYER_BLOCKS, EMPLOYER_TERMS_OVERRIDES } from '../SourceCompliance.js';
import { contentSignalsFor } from '../httpCache/RobotsPolicy.js';
import { runTreating403AsPerResource } from '../ScrapeRunContext.js';
import { classifyTermsText, extractTermsLinks } from './EmployerTerms.js';
import { PageSignalsChecker, readJobPage } from './PageSignalsCheck.js';
import { PRIORITY_PER_EMPLOYER, publishedEmployerKeys, stubPagesOfEmployers } from './PriorityPages.js';
import { readPageDirectives } from './PageDirectives.js';
import { fetchTermsDocument } from '../terms/TermsDocuments.js';
import { countEmployerVerdicts, countPageOutcomes, listEmployerTerms, resetCursors, type EmployerTermsRecord } from './PageSignalsStore.js';

// What the page checks found, and a way to run them by hand (the server runs them in the background).
//   npm run pageSignals -- report [--all]      totals, employers left out, and employers kept whose terms only restate copyright law
//   npm run pageSignals -- run [--max N] [--components A,B] [--from-start]
//                                               read pages now (not while the server runs: it does the same)
//   npm run pageSignals -- page <url>          what one job page says (robots tags, markup, terms links)
//   npm run pageSignals -- fill-sample [--per-employer 20]
//                                               read now a sample of the pages of each employer with a published answer
//                                               whose stored ads have no description (Workday's give an ID), so its pay
//                                               transparency can be measured; the server's checks read these first

function describe(record: EmployerTermsRecord): string {
  return `  ${record.componentName} ${record.host} (${record.employer})\n    ${record.category ?? ''} ${record.termsUrl ?? ''}\n    "${(record.clause ?? '').slice(0, 300)}"`;
}

function report(all: boolean): void {
  console.log('Job pages read:', countPageOutcomes());
  console.log('Employers\' terms:', countEmployerVerdicts());
  console.log(`\nLeft out by hand (EMPLOYER_BLOCKS in SourceCompliance.ts): ${EMPLOYER_BLOCKS.length}`);
  for (const block of EMPLOYER_BLOCKS) console.log(`  ${block.component} ${block.employer} (${block.kind}): ${block.evidence}`);
  const blocked = listEmployerTerms(['block']);
  const limit = all ? Number.POSITIVE_INFINITY : 40;
  console.log(`\nLeft out by the terms check: ${blocked.length}${blocked.length > limit ? ` (first ${limit}; --all for every one)` : ''}`);
  for (const record of blocked.slice(0, limit)) console.log(describe(record));
  if (EMPLOYER_TERMS_OVERRIDES.length > 0) console.log(`\nKept despite the check (EMPLOYER_TERMS_OVERRIDES): ${EMPLOYER_TERMS_OVERRIDES.map((entry) => `${entry.component} ${entry.host}`).join(', ')}`);
  const withinLaw = listEmployerTerms(['within-law']);
  console.log(`\nKept: permission needed only beyond what copyright law allows (restates the law; decided 2026-09-28): ${withinLaw.length}`);
  for (const record of withinLaw.slice(0, limit)) console.log(describe(record));
}

async function run(args: string[]): Promise<void> {
  const value = (flag: string) => {
    const index = args.indexOf(flag);
    return index >= 0 ? args[index + 1] : undefined;
  };
  if (args.includes('--from-start')) resetCursors();
  const max = value('--max');
  const components = value('--components')?.split(',').map((name) => name.trim()).filter(Boolean);
  const checker = new PageSignalsChecker({ maxChecks: max ? Number(max) : undefined, components });
  const totals = await checker.runPass();
  console.log(JSON.stringify(totals, null, 2));
}

async function fillSample(args: string[]): Promise<void> {
  const index = args.indexOf('--per-employer');
  const perEmployer = index >= 0 ? Number(args[index + 1]) : PRIORITY_PER_EMPLOYER;
  const { pages: items, employers } = stubPagesOfEmployers(publishedEmployerKeys(), perEmployer);
  console.log(`${items.length} job page(s) of ${employers} employer(s) with published answers to read.`);
  const checker = new PageSignalsChecker({ items });
  const totals = await checker.runPass();
  console.log(JSON.stringify(totals, null, 2));
}

async function page(url: string): Promise<void> {
  const read = await runTreating403AsPerResource(() => readJobPage(url, true));
  console.log(`${read.outcome}${read.detail ? ` (${read.detail})` : ''} ${read.finalUrl}; ${read.html.length} characters read`);
  console.log('X-Robots-Tag:', read.xRobotsTag ?? '-');
  console.log('Directives:', readPageDirectives(read.xRobotsTag, read.html));
  console.log('Content-Signal:', contentSignalsFor(new URL(read.finalUrl)));
  for (const link of extractTermsLinks(read.html, read.finalUrl)) {
    try {
      const finding = classifyTermsText((await fetchTermsDocument(link.href, 'html', false, { quiet: true })).text);
      console.log(`Terms link "${link.label}" ${link.href}:`, finding ?? 'nothing against our use');
    } catch (error) {
      console.log(`Terms link "${link.label}" ${link.href}: unreadable (${String((error as Error).message ?? error).slice(0, 120)})`);
    }
  }
}

const [command = 'report', ...rest] = process.argv.slice(2);
process.env.LOG_SCRAPER_HTTP ??= 'errors';
if (command === 'run') await run(rest);
else if (command === 'page' && rest[0]) await page(rest[0]);
else if (command === 'fill-sample') await fillSample(rest);
else report(rest.includes('--all'));
