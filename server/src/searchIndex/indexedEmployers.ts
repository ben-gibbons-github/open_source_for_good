import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import { employerHasAnyAiData } from '../scraping/core/EmployerNameAlias.js';
import { geocodeUserLocation } from '../searching/searchDistance/geocode.js';
import { parseJobLocations } from '../searching/searchDistance/locationParts.js';
import { getEmployerImpactCategoriesForJob } from '../searching/EmployerImpactCategoryStore.js';
import { isEmployerImpactCategory, type EmployerImpactCategory } from '../searching/EmployerImpactCategory.js';
import { employerScores, scoreEmployer, withPageDetails } from '../searching/searchEmployers/scoreEmployer.js';
import { isRedFlagHidden } from '../searching/scorecard/RedFlagHiding.js';
import { MAX_LOCATION_CHARS, MAX_QUERY_CHARS, normalizePromptVersionFilter } from '../searching/searchMain/helpers.js';
import type { EmployerRecord, EmployerSearchPayload, EmployerSearchResult, RankedEmployerWrapper } from '../searching/searchEmployers/EmployerSearchInterfaces.js';
import { getCachedLocation } from '../utils/NameToLonLatCache.js';
import { resolveEmployer, resolveRankingEmployer, type EmployerMemo } from './indexedJobs.js';
import { employerQueryTerms, employerMatchExpression } from './searchText.js';
import type { SearchIndexStore } from './SearchIndexStore.js';
import { matchingCompanies } from './companyNameMatch.js';

const MAX_EMPLOYER_QUERY_TERMS = 8;

// The Companies tab with SEARCH_BACKEND=index: company records come from the summaries the index
// maintenance pass stores (derivedData.ts) instead of grouping every job in memory. A query matches
// a company's name and first titles through the index's employers_fts table (word prefixes), and a
// company's name however it's spaced ("code org", "codeorg", "Code.org": companyNameMatch.ts); companies
// named like the query come first.

interface EmployerSummaryRow {
  id: number;
  employer_key: string;
  name: string;
  job_count: number;
  remote_count: number;
  hybrid_count: number;
  onsite_count: number;
  sample_titles: string;
  locations: string;
}

interface IndexedEmployerRecord extends EmployerRecord {
  id: number;
  key: string;
  remoteCount: number;
  hybridCount: number;
  onsiteCount: number;
}

// Same order as SearchEmployers.getEmployerBadgeSlotRank (kept here to avoid an import cycle).
function badgeSlotRank(wrapper: Pick<RankedEmployerWrapper, 'employerImpactCategories'>, category: EmployerImpactCategory): number {
  const slotIndex = wrapper.employerImpactCategories.indexOf(category);
  return slotIndex === -1 ? Number.POSITIVE_INFINITY : slotIndex;
}

// Records rank every company by scores alone; AI summaries are only needed for the companies a
// response returns, so records keep a text-free copy and the page gets the full one.
function withoutTexts(employer: ScrapedEmployer): ScrapedEmployer {
  return {
    ...employer,
    ai_summary: '',
    ai_red_flag_summary: '',
    ai_impact_summary: '',
    employeeQualityOfLifeSummary: '',
    aiPrompt: undefined,
  };
}

// Most companies have no AI data: their records share one bare employer (scores are all zero; the
// displayed name comes from the record) and one empty category list.
const NO_AI_DATA: ScrapedEmployer = Object.freeze({
  name: '',
  ai_summary: '',
  ai_red_flag_summary: '',
  ai_score: 0,
  ai_red_flag_score: 0,
  ai_impact_summary: '',
  ai_impact_score: 0,
  employeeQualityOfLifeScore: 0,
  employeeQualityOfLifeSummary: '',
  promptVersion: '1.0',
}) as ScrapedEmployer;
const NO_CATEGORIES: EmployerImpactCategory[] = Object.freeze([]) as unknown as EmployerImpactCategory[];

function rankingEmployer(employer: ScrapedEmployer): ScrapedEmployer {
  return employerHasAnyAiData(employer) || employer.location_fallback ? employer : NO_AI_DATA;
}

function withFullEmployer<T extends EmployerRecord>(record: T): T {
  return { ...record, employer: resolveEmployer(record.name, new Map()) };
}

function categoriesOf(name: string): EmployerImpactCategory[] {
  const categories = getEmployerImpactCategoriesForJob({ company_name: name });
  return categories.length > 0 ? categories : NO_CATEGORIES;
}

function normalizeCompanyName(value: string | undefined | null): string {
  return String(value ?? '').trim().toLowerCase();
}

function normalizeLocationForContainment(location: string): string {
  return location.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim().replace(/\s+/g, ' ');
}

/** Label and point from the company's job locations that have coordinates, else its AI fallback location. */
function employerLocation(locations: string[], employer: ScrapedEmployer): { label: string; lat: number | null; lon: number | null; isFallback: boolean } {
  const located = locations.flatMap((location) => {
    const coordinates = getCachedLocation(parseJobLocations(location)[0] ?? location);
    return coordinates && Number.isFinite(coordinates.lat) && Number.isFinite(coordinates.lon) ? [{ location, coordinates }] : [];
  });
  if (located.length > 0) {
    const normalized = located.map(({ location }) => [normalizeLocationForContainment(location), location] as const);
    const folded = normalized.filter(([key]) => !normalized.some(([other]) => other.length > key.length && ` ${other} `.includes(` ${key} `)));
    return {
      label: folded.map(([, location]) => location).join(', '),
      lat: located[0].coordinates.lat,
      lon: located[0].coordinates.lon,
      isFallback: false,
    };
  }
  return { label: String(employer.location_fallback ?? '').trim(), lat: null, lon: null, isFallback: true };
}

export class EmployerDirectory {
  private records: IndexedEmployerRecord[] = [];
  private byKey = new Map<string, IndexedEmployerRecord>();
  private byId = new Map<number, IndexedEmployerRecord>();
  private loaded = false;
  private loading: Promise<void> | null = null;
  private generation = 0;

  constructor(private readonly store: SearchIndexStore) {}

  /** Forget loaded records (the stored summaries were rebuilt); the next use reloads them. */
  invalidate(): void {
    this.generation += 1;
    this.loaded = false;
    this.loading = null;
  }

  /**
   * Loads the records in chunks (yielding between them). Only the first load is waited for; a reload
   * after new summaries keeps serving the previous records until it's done.
   */
  ensureLoaded(): Promise<void> {
    if (this.loaded) return Promise.resolve();
    if (!this.loading) {
      const generation = this.generation;
      this.loading = this.load(generation).catch((error) => {
        if (this.generation === generation) this.loading = null;
        throw error;
      });
    }
    return this.records.length > 0 ? Promise.resolve() : this.loading;
  }

  private async load(generation: number): Promise<void> {
    const started = Date.now();
    const memo: EmployerMemo = new Map();
    const records: IndexedEmployerRecord[] = [];
    const readChunk = this.store.db.prepare(`SELECT id, employer_key, name, job_count, remote_count, hybrid_count, onsite_count, sample_titles, locations
      FROM employers WHERE id > ? ORDER BY id LIMIT 2000`);
    let lastId = 0;
    for (;;) {
      const rows = readChunk.all(lastId) as EmployerSummaryRow[];
      if (rows.length === 0) break;
      lastId = rows[rows.length - 1].id;
      for (const row of rows) records.push(this.toRecord(row, memo));
      await new Promise<void>((resolve) => setImmediate(resolve));
      if (generation !== this.generation) return;
    }
    this.records = records;
    this.byKey = new Map(records.map((record) => [record.key, record]));
    this.byId = new Map(records.map((record) => [record.id, record]));
    this.loaded = true;
    console.log(`[SearchIndex] Loaded ${records.length} company summaries in ${Date.now() - started}ms.`);
  }

  private toRecord(row: EmployerSummaryRow, memo: EmployerMemo): IndexedEmployerRecord {
    const employer = resolveRankingEmployer(row.name, memo);
    const location = employerLocation(JSON.parse(row.locations) as string[], employer);
    return {
      id: row.id,
      key: row.employer_key,
      name: row.name,
      jobs: [],
      employer: rankingEmployer(employer),
      locationLabel: location.label,
      locationLat: location.lat,
      locationLon: location.lon,
      locationIsFallback: location.isFallback,
      employerImpactCategories: categoriesOf(row.name),
      remoteCount: row.remote_count,
      hybridCount: row.hybrid_count,
      onsiteCount: row.onsite_count,
      summary: {
        jobCount: row.job_count,
        hasRemoteJobs: row.remote_count > 0,
        sampleJobTitles: JSON.parse(row.sample_titles) as string[],
      },
    };
  }

  /** New AI data for an employer: its record picks it up. */
  refreshEmployer(employer: ScrapedEmployer): void {
    if (!this.loaded) return;
    const record = this.byKey.get(normalizeCompanyName(employer.name));
    if (record) record.employer = rankingEmployer(resolveRankingEmployer(record.name, new Map()));
  }

  async record(companyName: string): Promise<EmployerRecord | null> {
    await this.ensureLoaded();
    const record = this.byKey.get(normalizeCompanyName(companyName));
    return record ? withFullEmployer(record) : null;
  }

  private matchingIds(query: string): Set<number> {
    const expression = employerMatchExpression(query, MAX_EMPLOYER_QUERY_TERMS);
    return new Set(this.store.db.prepare('SELECT rowid FROM employers_fts WHERE employers_fts MATCH ?').pluck().all(expression) as number[]);
  }

  async search(payload: EmployerSearchPayload): Promise<EmployerSearchResult> {
    await this.ensureLoaded();
    const rawQuery = typeof payload.query === 'string' ? payload.query.slice(0, MAX_QUERY_CHARS) : '';
    // Each word is a prefix scan of the names index, run on the server's one thread: 400 words held it for 27 s
    // (2026-10-06 security audit). A name's first few distinct words find it.
    const queryTerms = [...new Set(employerQueryTerms(rawQuery))]
      .slice(0, MAX_EMPLOYER_QUERY_TERMS);

    const hiddenCompanies = new Set((payload.hiddenCompanies ?? []).map((name) => normalizeCompanyName(name)));
    const locationText = typeof payload.locationText === 'string' ? payload.locationText.slice(0, MAX_LOCATION_CHARS) : '';
    const userLocation = locationText.trim().length > 0 ? await geocodeUserLocation(locationText) : null;
    const includeRemoteJobs = payload.includeRemoteJobs !== false;
    const includeInPersonJobs = payload.includeInPersonJobs !== false;
    const includeHybridJobs = payload.includeHybridJobs !== false;
    const promptVersionFilter = normalizePromptVersionFilter(payload.promptVersionFilter);

    const named = queryTerms.length > 0 ? matchingCompanies(this.store.db, rawQuery, { prefix: true, shortExact: true }) : [];
    const nameMatch = new Map(named.map((company) => [company.id, company.match]));
    const candidates = queryTerms.length > 0
      ? [...new Set([...this.matchingIds(rawQuery), ...nameMatch.keys()])].flatMap((id) => this.byId.get(id) ?? [])
      : this.records;
    const matched = candidates.filter((record) => (
      !hiddenCompanies.has(normalizeCompanyName(record.name))
      && !isRedFlagHidden(record.name)
      && ((includeHybridJobs && record.hybridCount > 0) || (includeRemoteJobs && record.remoteCount > 0) || (includeInPersonJobs && record.onsiteCount > 0))
      && (!promptVersionFilter || record.employer.promptVersion === promptVersionFilter)
    ));

    const userLat = userLocation?.lat ?? null;
    const userLon = userLocation?.lon ?? null;
    // Ranked by the numbers alone (employerScores); only the page's companies get whole results (scoreEmployer, below).
    const scored = matched.map((record) => ({ record, totalScore: employerScores(record, userLat, userLon, payload.scoreWeights).totalScore }));
    const nameRank = (record: IndexedEmployerRecord) => {
      const match = nameMatch.get(record.id);
      return match === 'exact' ? 0 : match === 'prefix' ? 1 : 2;
    };
    scored.sort((a, b) => nameRank(a.record) - nameRank(b.record) || b.totalScore - a.totalScore);
    const prioritizedCategory = isEmployerImpactCategory(payload.prioritizedEmployerImpactCategory) ? payload.prioritizedEmployerImpactCategory : null;
    const ranked = prioritizedCategory
      ? [...scored].sort((a, b) => badgeSlotRank(a.record, prioritizedCategory) - badgeSlotRank(b.record, prioritizedCategory))
      : scored;

    const start = Number.isInteger(payload.start) ? Number(payload.start) : 0;
    const end = Number.isInteger(payload.end) ? Number(payload.end) : ranked.length;
    const shouldReturnWholeSet = start < 0 || end < 0 || end <= start;
    const page = shouldReturnWholeSet ? ranked : ranked.slice(start, end);
    // The returned companies get their AI summaries; a page (not the whole set) also gets its summaries' sources and
    // the pay range of its jobs (withPageDetails).
    const wrappers = page.map(({ record }) => scoreEmployer(withFullEmployer(record), userLat, userLon, payload.scoreWeights));
    return {
      matched: shouldReturnWholeSet ? wrappers : await Promise.all(wrappers.map((wrapper) => withPageDetails(wrapper))),
      size: ranked.length,
    };
  }
}
