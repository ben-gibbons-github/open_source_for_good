/**
 * ClientSaveLoad.ts
 * Handles saving and loading user-specific local data (notes, scores, etc.)
 * backed by localStorage. All keys are namespaced to avoid collisions.
 */

import { isEmployerImpactCategory, type EmployerImpactCategory } from './EmployerImpactCategory';
import { DEFAULT_USER_MULTIPLIERS } from '../../server/src/shared/scoreMultipliers';

/** The seniority filter's levels (server searchIndex/seniority.ts; the sidebar's SENIORITY_OPTIONS). */
const SENIORITY_VALUES = ['intern', 'entry', 'mid', 'senior', 'lead', 'manager', 'director', 'executive'];

/** The staffing agency and job board filter (server SearchPayload.middlemen): show them, hide them, or show only them. */
export type MiddlemanFilter = 'include' | 'exclude' | 'only';

export function toMiddlemanFilter(value: unknown): MiddlemanFilter {
  return value === 'exclude' || value === 'only' ? value : 'include';
}

const PRIORITIZED_EMPLOYER_IMPACT_CATEGORY_KEY = 'jobFinder_prioritizedEmployerImpactCategory_v1';

export function loadPrioritizedEmployerImpactCategory(): EmployerImpactCategory | null {
  if (typeof window === 'undefined') {
    return null;
  }

  try {
    const raw = window.localStorage.getItem(PRIORITIZED_EMPLOYER_IMPACT_CATEGORY_KEY);
    return isEmployerImpactCategory(raw) ? raw : null;
  } catch {
    return null;
  }
}

export function savePrioritizedEmployerImpactCategory(category: EmployerImpactCategory | null): void {
  if (typeof window === 'undefined') {
    return;
  }

  try {
    if (category) {
      window.localStorage.setItem(PRIORITIZED_EMPLOYER_IMPACT_CATEGORY_KEY, category);
    } else {
      window.localStorage.removeItem(PRIORITIZED_EMPLOYER_IMPACT_CATEGORY_KEY);
    }
  } catch {
    /* ignore */
  }
}


export interface UserJobNote {
  notes: string;
  userScore: number | null;
}

export interface UserNotesState {
  perJob: Record<string, UserJobNote>;
  perCompany: Record<string, UserJobNote>;
}

export type UserNotesDailyActivity = Record<string, number>;
export type DailyCountByDay = Record<string, number>;

export interface DailyScoreBreakdown {
  points: number;
  jobsViewed: number;
  commentsWritten: number;
  userCreatedJobs: number;
}

export type DailyScoreBreakdownByDay = Record<string, DailyScoreBreakdown>;

export type UserRatingMode = 'none' | 'sort' | 'ratedOnly' | 'hideRated';

export type CompanyTagColor = 'red' | 'orange' | 'yellow' | 'green' | 'blue' | 'purple';
export type CompanyColorTagsByCompany = Record<string, CompanyTagColor[]>;

export interface ClientSearchSettings {
  query: string;
  locationText: string;
  resumeText: string;
  uploadedResumeName: string;
  /** false pauses résumé matching without deleting the résumé (the owner, 2026-12-13): searches send no résumé text. Absent reads as true. */
  resumeMatchingEnabled?: boolean;
  userRatingMode: UserRatingMode;
  includeRemoteJobs: boolean;
  includeInPersonJobs?: boolean;
  includeHybridJobs?: boolean;
  /** The sidebar's seniority filter (a level such as 'entry'), or null for any. */
  seniority?: string | null;
  /** Jobs shown under a staffing agency or a job board: shown (the default), hidden, or the only ones shown. */
  middlemen?: MiddlemanFilter;
  hideApplied: boolean;
  hideTagColors: CompanyTagColor[];
  scoreWeights: {
    resume: number;
    impact: number;
    location: number;
    fresh: number;
    audit: number;
    qualityOfLife: number;
    salary: number;
  };
}

export interface AddedJobDraft {
  name: string;
  companyName: string;
  location: string;
  remote: string;
  type: string;
  description: string;
  sourceUrl: string;
  userScore: number | null;
}

export interface AddedLocalJob extends AddedJobDraft {
  id: string;
  posted: string;
}

export type JobStatus = 'none' | 'applied' | 'interviewing' | 'accepted' | 'rejected';

export interface JobStatusHistoryEntry {
  changedAt: string;
  beforeStatus: JobStatus;
  afterStatus: JobStatus;
}

export interface JobStatusRecord {
  currentStatus: JobStatus;
  history: JobStatusHistoryEntry[];
}

export type JobStatusesByUrl = Record<string, JobStatusRecord>;
export type JobStatusesByCompany = Record<string, JobStatusRecord>;

const LEGACY_USER_NOTES_KEY = 'jobFinder_userNotes_v1';
const USER_JOB_NOTES_KEY = 'jobFinder_userJobNotes_v2';
const USER_COMPANY_NOTES_KEY = 'jobFinder_userCompanyNotes_v1';
const USER_COMPANY_COLOR_TAGS_LOCAL_STORAGE_KEY = 'jobFinder_userCompanyColorTags_v1';
const CLIENT_SEARCH_SETTINGS_KEY = 'jobFinder_clientSearchSettings_v1';
const USER_NOTES_DAILY_ACTIVITY_KEY = 'jobFinder_userNotesDailyActivity_v1';
const USER_NOTES_DAILY_ACTIVITY_MAX_DAYS = 120;
const JOBS_VIEWED_DAILY_ACTIVITY_KEY = 'jobFinder_jobsViewedDailyActivity_v1';
const JOBS_VIEWED_DAILY_URLS_KEY = 'jobFinder_jobsViewedDailyUrls_v1';
const COMMENTS_WRITTEN_DAILY_ACTIVITY_KEY = 'jobFinder_commentsWrittenDailyActivity_v1';
const USER_CREATED_JOBS_DAILY_ACTIVITY_KEY = 'jobFinder_userCreatedJobsDailyActivity_v1';
const DAILY_SCORE_BREAKDOWN_KEY = 'jobFinder_dailyScoreBreakdown_v1';
const ADDED_JOBS_LOCAL_STORAGE_KEY = 'jobFinder_addedJobs_v1';
const ADDED_JOBS_MAX_ITEMS = 24;
const HIGHLIGHTED_JOB_URL_LOCAL_STORAGE_KEY = 'jobFinder_highlightedJobUrl_v1';
const SAVED_JOB_IDS_LOCAL_STORAGE_KEY = 'jobFinder_savedJobIds_v1';
const SAVED_EMPLOYERS_LOCAL_STORAGE_KEY = 'jobFinder_savedEmployers_v1';
const INTERACTED_JOB_WRAPPERS_LOCAL_STORAGE_KEY = 'jobFinder_interactedJobWrappers_v1';
const JOB_STATUSES_LOCAL_STORAGE_KEY = 'jobFinder_jobStatuses_v1';
const JOB_STATUSES_BY_COMPANY_LOCAL_STORAGE_KEY = 'jobFinder_companyStatuses_v1';
const COMPANY_TAG_COLORS: CompanyTagColor[] = ['red', 'orange', 'yellow', 'green', 'blue', 'purple'];

const JOB_STATUS_VALUES: JobStatus[] = ['none', 'applied', 'interviewing', 'accepted', 'rejected'];

/** Bumped when a default weight changes, so saved settings holding the old default read as the new one. */
const WEIGHTS_VERSION = 5;      // 5 (2026-12-12): the default salary multiplier is 1 (its 0.5 is now a built-in base); a saved 0.5 reads as 1

const DEFAULT_CLIENT_SEARCH_SETTINGS: ClientSearchSettings = {
  query: '',
  locationText: '',
  resumeText: '',
  uploadedResumeName: '',
  userRatingMode: 'none',
  includeRemoteJobs: true,
  includeInPersonJobs: true,
  hideApplied: false,
  hideTagColors: [],
  // 1x for every score, from the one shared file the server reads too (server/src/shared/scoreMultipliers.ts); the built-in bases stack on top.
  scoreWeights: { ...DEFAULT_USER_MULTIPLIERS },
};

function normalizeCompanyKey(name: unknown): string {
  return String(name ?? '').trim().toLowerCase();
}

function normalizeCompanyTagColor(value: unknown): CompanyTagColor | null {
  const normalized = String(value ?? '').trim().toLowerCase();
  if (COMPANY_TAG_COLORS.includes(normalized as CompanyTagColor)) {
    return normalized as CompanyTagColor;
  }
  return null;
}

function normalizeCompanyTagColorList(input: unknown): CompanyTagColor[] {
  if (!Array.isArray(input)) {
    return [];
  }

  const unique = new Set<CompanyTagColor>();
  for (const color of input) {
    const normalized = normalizeCompanyTagColor(color);
    if (normalized) {
      unique.add(normalized);
    }
  }

  return COMPANY_TAG_COLORS.filter((color) => unique.has(color));
}

function normalizeCompanyColorTagsByCompany(input: unknown): CompanyColorTagsByCompany {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {};
  }

  const normalized: CompanyColorTagsByCompany = {};
  for (const [companyName, colorList] of Object.entries(input as Record<string, unknown>)) {
    const key = normalizeCompanyKey(companyName);
    if (!key) {
      continue;
    }
    const colors = normalizeCompanyTagColorList(colorList);
    if (colors.length > 0) {
      normalized[key] = colors;
    }
  }

  return normalized;
}

function normalizeAddedJobUserScore(value: unknown): number | null {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) {
    return null;
  }
  return Math.max(0, Math.min(100, Math.round(parsed)));
}

function normalizeAddedLocalJob(value: unknown): AddedLocalJob | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return null;
  }

  const raw = value as Record<string, unknown>;
  const name = String(raw.name ?? '').trim();
  const companyName = String(raw.companyName ?? '').trim();
  const sourceUrl = String(raw.sourceUrl ?? '').trim();
  if (!name || !companyName || !sourceUrl) {
    return null;
  }

  const id = String(raw.id ?? '').trim() || `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
  const posted = String(raw.posted ?? '').trim() || new Date().toISOString();

  return {
    id,
    name,
    companyName,
    location: String(raw.location ?? 'Unknown').trim() || 'Unknown',
    remote: String(raw.remote ?? 'Unknown').trim() || 'Unknown',
    type: String(raw.type ?? 'Unknown').trim() || 'Unknown',
    description: String(raw.description ?? '').trim(),
    sourceUrl,
    posted,
    userScore: normalizeAddedJobUserScore(raw.userScore),
  };
}

function normalizeAddedLocalJobs(input: unknown): AddedLocalJob[] {
  if (!Array.isArray(input)) {
    return [];
  }

  const dedupBySourceUrl = new Map<string, AddedLocalJob>();
  for (const row of input) {
    const normalized = normalizeAddedLocalJob(row);
    if (!normalized) {
      continue;
    }
    dedupBySourceUrl.set(normalized.sourceUrl, normalized);
  }

  return Array.from(dedupBySourceUrl.values()).slice(-ADDED_JOBS_MAX_ITEMS);
}

function readAddedJobsFromLocalStorage(): AddedLocalJob[] {
  if (typeof window === 'undefined') {
    return [];
  }

  try {
    const raw = window.localStorage.getItem(ADDED_JOBS_LOCAL_STORAGE_KEY);
    if (!raw) {
      return [];
    }
    return normalizeAddedLocalJobs(JSON.parse(raw) as unknown);
  } catch {
    return [];
  }
}

export function loadAddedJobs(): AddedLocalJob[] {
  return readAddedJobsFromLocalStorage();
}

export function saveAddedJobs(jobs: AddedLocalJob[]): AddedLocalJob[] {
  const normalized = normalizeAddedLocalJobs(jobs);
  const serialized = JSON.stringify(normalized);

  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(ADDED_JOBS_LOCAL_STORAGE_KEY, serialized);
    } catch {
      // Local storage unavailable or quota exceeded; fail silently.
    }
  }

  return normalized;
}

function normalizeHighlightedJobUrl(value: unknown): string {
  return String(value ?? '').trim();
}

function normalizeSavedJobIds(input: unknown): string[] {
  const values = Array.isArray(input) ? input : [input];
  return Array.from(new Set(
    values
      .map((value) => String(value ?? '').trim())
      .filter((value) => value.length > 0),
  ));
}

function normalizeInteractedJobWrappers(input: unknown): Record<string, any> {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {};
  }

  const normalized: Record<string, any> = {};
  for (const [sourceUrl, wrapper] of Object.entries(input as Record<string, any>)) {
    const key = String(sourceUrl ?? '').trim();
    const wrapperSourceUrl = String(wrapper?.job?.source_url ?? '').trim();
    if (!key || !wrapper || typeof wrapper !== 'object' || !wrapperSourceUrl) {
      continue;
    }
    normalized[key] = wrapper;
  }
  return normalized;
}

function normalizeJobStatus(value: unknown): JobStatus {
  const normalized = String(value ?? '').trim().toLowerCase();
  return JOB_STATUS_VALUES.includes(normalized as JobStatus) ? (normalized as JobStatus) : 'none';
}

function normalizeJobStatusHistoryEntry(value: unknown): JobStatusHistoryEntry | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return null;
  }

  const raw = value as Record<string, unknown>;
  const changedAt = String(raw.changedAt ?? '').trim();
  const beforeStatus = normalizeJobStatus(raw.beforeStatus);
  const afterStatus = normalizeJobStatus(raw.afterStatus);

  if (!changedAt) {
    return null;
  }

  return {
    changedAt,
    beforeStatus,
    afterStatus,
  };
}

function normalizeJobStatusRecord(value: unknown): JobStatusRecord | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return null;
  }

  const raw = value as Record<string, unknown>;
  const currentStatus = normalizeJobStatus(raw.currentStatus ?? raw.status);
  const history = Array.isArray(raw.history)
    ? raw.history.map((entry) => normalizeJobStatusHistoryEntry(entry)).filter((entry): entry is JobStatusHistoryEntry => entry !== null)
    : [];

  return {
    currentStatus,
    history,
  };
}

function normalizeJobStatusesByUrl(input: unknown): JobStatusesByUrl {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {};
  }

  const normalized: JobStatusesByUrl = {};
  for (const [sourceUrl, value] of Object.entries(input as Record<string, unknown>)) {
    const key = String(sourceUrl ?? '').trim();
    if (!key) {
      continue;
    }

    const record = normalizeJobStatusRecord(value);
    if (!record) {
      continue;
    }

    if (record.currentStatus === 'none' && record.history.length === 0) {
      continue;
    }

    normalized[key] = record;
  }

  return normalized;
}

export function loadHighlightedJobUrl(): string {
  if (typeof window === 'undefined') {
    return '';
  }

  try {
    const raw = window.localStorage.getItem(HIGHLIGHTED_JOB_URL_LOCAL_STORAGE_KEY);
    return normalizeHighlightedJobUrl(raw);
  } catch {
    return '';
  }
}

export function saveHighlightedJobUrl(sourceUrl?: string | null): string {
  const normalized = normalizeHighlightedJobUrl(sourceUrl);

  if (typeof window !== 'undefined') {
    try {
      if (normalized) {
        window.localStorage.setItem(HIGHLIGHTED_JOB_URL_LOCAL_STORAGE_KEY, normalized);
      } else {
        window.localStorage.removeItem(HIGHLIGHTED_JOB_URL_LOCAL_STORAGE_KEY);
      }
    } catch {
      // Local storage unavailable.
    }
  }

  return normalized;
}

export function loadSavedJobIds(): string[] {
  if (typeof window === 'undefined') {
    return [];
  }

  try {
    const raw = window.localStorage.getItem(SAVED_JOB_IDS_LOCAL_STORAGE_KEY);
    if (raw) {
      return normalizeSavedJobIds(JSON.parse(raw));
    }

    const legacyHighlightedJobUrl = loadHighlightedJobUrl();
    return legacyHighlightedJobUrl ? [legacyHighlightedJobUrl] : [];
  } catch {
    const legacyHighlightedJobUrl = loadHighlightedJobUrl();
    return legacyHighlightedJobUrl ? [legacyHighlightedJobUrl] : [];
  }
}

export function saveSavedJobIds(jobIds: unknown): string[] {
  const normalized = normalizeSavedJobIds(jobIds);

  if (typeof window !== 'undefined') {
    try {
      if (normalized.length > 0) {
        window.localStorage.setItem(SAVED_JOB_IDS_LOCAL_STORAGE_KEY, JSON.stringify(normalized));
      } else {
        window.localStorage.removeItem(SAVED_JOB_IDS_LOCAL_STORAGE_KEY);
      }
      window.localStorage.removeItem(HIGHLIGHTED_JOB_URL_LOCAL_STORAGE_KEY);
    } catch {
      // Local storage unavailable.
    }
  }

  return normalized;
}

export function loadSavedEmployers<T = any>(): T[] {
  try {
    const raw = window.localStorage.getItem(SAVED_EMPLOYERS_LOCAL_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed as T[] : [];
  } catch {
    return [];
  }
}

export function saveSavedEmployers<T = any>(employers: T[]): T[] {
  const normalized = Array.isArray(employers) ? employers : [];
  try {
    if (normalized.length > 0) {
      window.localStorage.setItem(SAVED_EMPLOYERS_LOCAL_STORAGE_KEY, JSON.stringify(normalized));
    } else {
      window.localStorage.removeItem(SAVED_EMPLOYERS_LOCAL_STORAGE_KEY);
    }
  } catch {
    // Local persistence is best effort, matching the existing client save helpers.
  }
  return normalized;
}

const SCORED_JOBS_SAVED_MIGRATION_KEY = 'jobFinder_scoredJobsSaved_v1';

/**
 * Saved jobs, once including every job that had a user score when the Saved list stopped listing scored
 * jobs by itself (2026-09-29). The list used to show saved jobs plus any job with a user score (its own or
 * its company's), which couldn't be removed; now scoring a job saves it, so those jobs are saved once here
 * and none drop out of the list.
 */
export function loadSavedJobIdsWithScoredJobs(): string[] {
  const saved = loadSavedJobIds();
  if (typeof window === 'undefined') {
    return saved;
  }

  try {
    if (window.localStorage.getItem(SCORED_JOBS_SAVED_MIGRATION_KEY)) {
      return saved;
    }
    const notes = loadAllUserNotes();
    const hasScore = (note: UserJobNote | undefined) => Number.isFinite(note?.userScore ?? NaN);
    const scored = Object.keys(notes.perJob).filter((jobUrl) => hasScore(notes.perJob[jobUrl]));
    for (const [jobUrl, wrapper] of Object.entries(loadInteractedJobWrappers())) {
      if (hasScore(notes.perCompany[normalizeCompanyKey(wrapper?.job?.company_name)])) scored.push(jobUrl);
    }
    const merged = saveSavedJobIds([...saved, ...scored.filter((jobUrl) => !saved.includes(jobUrl))]);
    window.localStorage.setItem(SCORED_JOBS_SAVED_MIGRATION_KEY, '1');
    return merged;
  } catch {
    return saved;
  }
}

export function loadInteractedJobWrappers(): Record<string, any> {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(INTERACTED_JOB_WRAPPERS_LOCAL_STORAGE_KEY);
    return raw ? normalizeInteractedJobWrappers(JSON.parse(raw)) : {};
  } catch {
    return {};
  }
}

export function saveInteractedJobWrappers(wrappers: Record<string, any>): Record<string, any> {
  const normalized = normalizeInteractedJobWrappers(wrappers);

  if (typeof window !== 'undefined') {
    try {
      if (Object.keys(normalized).length > 0) {
        window.localStorage.setItem(INTERACTED_JOB_WRAPPERS_LOCAL_STORAGE_KEY, JSON.stringify(normalized));
      } else {
        window.localStorage.removeItem(INTERACTED_JOB_WRAPPERS_LOCAL_STORAGE_KEY);
      }
    } catch {
      // Local storage unavailable or quota exceeded; fail silently.
    }
  }

  return normalized;
}

function readJobStatusesFromLocalStorage(): JobStatusesByUrl {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(JOB_STATUSES_LOCAL_STORAGE_KEY);
    if (!raw) {
      return {};
    }

    return normalizeJobStatusesByUrl(JSON.parse(raw) as unknown);
  } catch {
    return {};
  }
}

export function loadJobStatusesByUrl(): JobStatusesByUrl {
  return readJobStatusesFromLocalStorage();
}

export function saveJobStatusesByUrl(data: JobStatusesByUrl): JobStatusesByUrl {
  const normalized = normalizeJobStatusesByUrl(data);
  const serialized = JSON.stringify(normalized);

  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(JOB_STATUSES_LOCAL_STORAGE_KEY, serialized);
    } catch {
      // Local storage unavailable or quota exceeded; fail silently.
    }
  }

  return normalized;
}

// ── Company-keyed status (v2) ────────────────────────────────────────────────

function normalizeJobStatusesByCompany(input: unknown): JobStatusesByCompany {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return {};
  const normalized: JobStatusesByCompany = {};
  for (const [key, value] of Object.entries(input as Record<string, unknown>)) {
    const k = normalizeCompanyKey(key);
    if (!k) continue;
    const record = normalizeJobStatusRecord(value);
    if (!record) continue;
    if (record.currentStatus === 'none' && record.history.length === 0) continue;
    normalized[k] = record;
  }
  return normalized;
}

export function loadJobStatusesByCompany(): JobStatusesByCompany {
  if (typeof window === 'undefined') {
    return {};
  }
  try {
    const raw = window.localStorage.getItem(JOB_STATUSES_BY_COMPANY_LOCAL_STORAGE_KEY);
    if (raw) {
      return normalizeJobStatusesByCompany(JSON.parse(raw) as unknown);
    }
  } catch { /* ignore */ }
  return {};
}

export function saveJobStatusesByCompany(data: JobStatusesByCompany): JobStatusesByCompany {
  const normalized = normalizeJobStatusesByCompany(data);
  const serialized = JSON.stringify(normalized);
  if (typeof window !== 'undefined') {
    try { window.localStorage.setItem(JOB_STATUSES_BY_COMPANY_LOCAL_STORAGE_KEY, serialized); } catch { /* ignore */ }
  }
  return normalized;
}

export function setJobStatusByCompany(
  current: JobStatusesByCompany,
  companyName: string,
  nextStatus: JobStatus,
): JobStatusesByCompany {
  const key = normalizeCompanyKey(companyName);
  if (!key) return current;
  const normalized = normalizeJobStatus(nextStatus);
  const existing = current[key] ?? { currentStatus: 'none', history: [] };
  if (existing.currentStatus === normalized) return current;
  const updated = {
    ...current,
    [key]: {
      currentStatus: normalized,
      history: [
        ...existing.history,
        { changedAt: new Date().toISOString(), beforeStatus: existing.currentStatus, afterStatus: normalized },
      ],
    } as JobStatusRecord,
  };
  return saveJobStatusesByCompany(updated);
}

/**
 * Migrate old per-URL status records to per-company.
 * urlToCompany: mapping of job source_url -> company_name (from search results).
 * Only migrates entries not already present in the company store.
 */
export function migrateJobStatusesToCompany(
  byUrl: JobStatusesByUrl,
  byCompany: JobStatusesByCompany,
  urlToCompany: Record<string, string>,
): JobStatusesByCompany {
  let changed = false;
  const result = { ...byCompany };
  for (const [url, record] of Object.entries(byUrl)) {
    const rawCompany = urlToCompany[url];
    if (!rawCompany) continue;
    const key = normalizeCompanyKey(rawCompany);
    if (!key || result[key]) continue; // don't overwrite existing company status
    result[key] = record;
    changed = true;
  }
  if (changed) saveJobStatusesByCompany(result);
  return result;
}

export function setJobStatusByUrl(
  current: JobStatusesByUrl,
  sourceUrl: string,
  nextStatus: JobStatus,
): JobStatusesByUrl {
  const normalizedSourceUrl = String(sourceUrl ?? '').trim();
  if (!normalizedSourceUrl) {
    return current;
  }

  const normalizedNextStatus = normalizeJobStatus(nextStatus);
  const existing = current[normalizedSourceUrl] ?? { currentStatus: 'none', history: [] };
  if (existing.currentStatus === normalizedNextStatus) {
    return current;
  }

  const nextRecord: JobStatusRecord = {
    currentStatus: normalizedNextStatus,
    history: [
      ...existing.history,
      {
        changedAt: new Date().toISOString(),
        beforeStatus: existing.currentStatus,
        afterStatus: normalizedNextStatus,
      },
    ],
  };

  const updated = {
    ...current,
    [normalizedSourceUrl]: nextRecord,
  };

  return saveJobStatusesByUrl(updated);
}

function readCompanyColorTagsFromLocalStorage(): CompanyColorTagsByCompany {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(USER_COMPANY_COLOR_TAGS_LOCAL_STORAGE_KEY);
    if (!raw) {
      return {};
    }

    return normalizeCompanyColorTagsByCompany(JSON.parse(raw) as unknown);
  } catch {
    return {};
  }
}

export function loadCompanyColorTagsByCompany(): CompanyColorTagsByCompany {
  return readCompanyColorTagsFromLocalStorage();
}

export function saveCompanyColorTagsByCompany(data: CompanyColorTagsByCompany): CompanyColorTagsByCompany {
  const normalized = normalizeCompanyColorTagsByCompany(data);
  const serialized = JSON.stringify(normalized);

  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(USER_COMPANY_COLOR_TAGS_LOCAL_STORAGE_KEY, serialized);
    } catch {
      // Local storage unavailable or quota exceeded; fail silently.
    }
  }

  return normalized;
}

export function saveCompanyColorTags(companyName: string, colors: CompanyTagColor[]): CompanyColorTagsByCompany {
  const current = loadCompanyColorTagsByCompany();
  const key = normalizeCompanyKey(companyName);
  if (!key) {
    return current;
  }

  const normalizedColors = normalizeCompanyTagColorList(colors);
  if (normalizedColors.length === 0) {
    const { [key]: _removed, ...rest } = current;
    return saveCompanyColorTagsByCompany(rest);
  }

  return saveCompanyColorTagsByCompany({
    ...current,
    [key]: normalizedColors,
  });
}

function getLocalDateKey(date = new Date()): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function normalizeDailyActivityEntries(input: unknown): UserNotesDailyActivity {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {};
  }

  const entries = Object.entries(input as Record<string, unknown>)
    .map(([rawDay, rawCount]) => {
      const day = String(rawDay ?? '').trim();
      const count = Number(rawCount);
      return [day, Math.max(0, Math.floor(count))] as const;
    })
    .filter(([day, count]) => /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(count) && count > 0)
    .sort(([dayA], [dayB]) => dayA.localeCompare(dayB));

  const trimmedEntries = entries.slice(-USER_NOTES_DAILY_ACTIVITY_MAX_DAYS);
  return Object.fromEntries(trimmedEntries);
}

function readDailyActivityFromLocalStorage(cacheKey: string): DailyCountByDay {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(cacheKey);
    if (!raw) {
      return {};
    }
    const parsed = JSON.parse(raw) as unknown;
    return normalizeDailyActivityEntries(parsed);
  } catch {
    return {};
  }
}

function saveDailyActivityToLocalStorage(cacheKey: string, activity: DailyCountByDay): DailyCountByDay {
  const normalized = normalizeDailyActivityEntries(activity);

  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(cacheKey, JSON.stringify(normalized));
    } catch {
      // Storage quota exceeded or unavailable; fail silently.
    }
  }

  return normalized;
}

function incrementLocalDailyActivity(cacheKey: string, points = 1): DailyCountByDay {
  const current = readDailyActivityFromLocalStorage(cacheKey);
  const dayKey = getLocalDateKey();
  const next: DailyCountByDay = {
    ...current,
    [dayKey]: Math.max(0, Math.floor(Number(current[dayKey] ?? 0))) + Math.max(0, Math.floor(Number(points ?? 0))),
  };

  return saveDailyActivityToLocalStorage(cacheKey, next);
}

function readDailyUrlEntries(cacheKey: string): Record<string, string[]> {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(cacheKey);
    if (!raw) {
      return {};
    }

    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {};
    }

    const normalized: Record<string, string[]> = {};
    for (const [day, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) {
        continue;
      }

      const urls = Array.isArray(value)
        ? Array.from(
            new Set(
              value
                .map((entry) => String(entry ?? '').trim())
                .filter((entry) => entry.length > 0),
            ),
          )
        : [];

      if (urls.length > 0) {
        normalized[day] = urls;
      }
    }

    const sortedDays = Object.keys(normalized).sort((a, b) => a.localeCompare(b));
    const keptDays = sortedDays.slice(-USER_NOTES_DAILY_ACTIVITY_MAX_DAYS);
    return Object.fromEntries(keptDays.map((day) => [day, normalized[day]]));
  } catch {
    return {};
  }
}

function saveDailyUrlEntries(cacheKey: string, entries: Record<string, string[]>): Record<string, string[]> {
  const normalized = readDailyUrlEntries(cacheKey);
  const merged = { ...normalized, ...entries };

  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(cacheKey, JSON.stringify(merged));
    } catch {
      // Storage quota exceeded or unavailable; fail silently.
    }
  }

  return merged;
}

function normalizeDailyScoreBreakdownEntries(input: unknown): DailyScoreBreakdownByDay {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {};
  }

  const normalized: DailyScoreBreakdownByDay = {};

  for (const [day, value] of Object.entries(input as Record<string, unknown>)) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) {
      continue;
    }

    const pointsRaw = Number((value as DailyScoreBreakdown | undefined)?.points ?? 0);
    const jobsRaw = Number((value as DailyScoreBreakdown | undefined)?.jobsViewed ?? 0);
    const commentsRaw = Number((value as DailyScoreBreakdown | undefined)?.commentsWritten ?? 0);
    const userCreatedJobsRaw = Number((value as DailyScoreBreakdown | undefined)?.userCreatedJobs ?? 0);

    const points = Number.isFinite(pointsRaw) ? Math.max(0, Math.floor(pointsRaw)) : 0;
    const jobsViewed = Number.isFinite(jobsRaw) ? Math.max(0, Math.floor(jobsRaw)) : 0;
    const commentsWritten = Number.isFinite(commentsRaw) ? Math.max(0, Math.floor(commentsRaw)) : 0;
    const userCreatedJobs = Number.isFinite(userCreatedJobsRaw) ? Math.max(0, Math.floor(userCreatedJobsRaw)) : 0;

    if (points > 0 || jobsViewed > 0 || commentsWritten > 0 || userCreatedJobs > 0) {
      normalized[day] = {
        points,
        jobsViewed,
        commentsWritten,
        userCreatedJobs,
      };
    }
  }

  const sortedDays = Object.keys(normalized).sort((a, b) => a.localeCompare(b));
  const keptDays = sortedDays.slice(-USER_NOTES_DAILY_ACTIVITY_MAX_DAYS);
  return Object.fromEntries(keptDays.map((day) => [day, normalized[day]]));
}

function readDailyScoreBreakdown(): DailyScoreBreakdownByDay {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(DAILY_SCORE_BREAKDOWN_KEY);
    if (!raw) {
      return {};
    }

    return normalizeDailyScoreBreakdownEntries(JSON.parse(raw) as unknown);
  } catch {
    return {};
  }
}

function saveDailyScoreBreakdown(entries: DailyScoreBreakdownByDay): DailyScoreBreakdownByDay {
  const normalized = normalizeDailyScoreBreakdownEntries(entries);

  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(DAILY_SCORE_BREAKDOWN_KEY, JSON.stringify(normalized));
    } catch {
      // Storage quota exceeded or unavailable; fail silently.
    }
  }

  return normalized;
}

function setDailyScoreBreakdownForDay(dayKey: string, partial: Partial<DailyScoreBreakdown>): DailyScoreBreakdownByDay {
  const current = readDailyScoreBreakdown();
  const existing = current[dayKey] ?? { points: 0, jobsViewed: 0, commentsWritten: 0, userCreatedJobs: 0 };
  const next: DailyScoreBreakdownByDay = {
    ...current,
    [dayKey]: {
      points: Number.isFinite(Number(partial.points))
        ? Math.max(0, Math.floor(Number(partial.points)))
        : existing.points,
      jobsViewed: Number.isFinite(Number(partial.jobsViewed))
        ? Math.max(0, Math.floor(Number(partial.jobsViewed)))
        : existing.jobsViewed,
      commentsWritten: Number.isFinite(Number(partial.commentsWritten))
        ? Math.max(0, Math.floor(Number(partial.commentsWritten)))
        : existing.commentsWritten,
      userCreatedJobs: Number.isFinite(Number(partial.userCreatedJobs))
        ? Math.max(0, Math.floor(Number(partial.userCreatedJobs)))
        : existing.userCreatedJobs,
    },
  };

  return saveDailyScoreBreakdown(next);
}

export function loadUserNotesDailyActivity(): UserNotesDailyActivity {
  return readDailyActivityFromLocalStorage(USER_NOTES_DAILY_ACTIVITY_KEY);
}

function saveUserNotesDailyActivity(activity: UserNotesDailyActivity): UserNotesDailyActivity {
  return saveDailyActivityToLocalStorage(USER_NOTES_DAILY_ACTIVITY_KEY, activity);
}

export function incrementUserNotesAddedToday(points = 1): UserNotesDailyActivity {
  const current = loadUserNotesDailyActivity();
  const dayKey = getLocalDateKey();
  const next: UserNotesDailyActivity = {
    ...current,
    [dayKey]: Math.max(0, Math.floor(Number(current[dayKey] ?? 0))) + Math.max(0, Math.floor(Number(points ?? 0))),
  };

  setDailyScoreBreakdownForDay(dayKey, { points: next[dayKey] ?? 0 });

  return saveUserNotesDailyActivity(next);
}

export function loadJobsViewedDailyActivity(): DailyCountByDay {
  return readDailyActivityFromLocalStorage(JOBS_VIEWED_DAILY_ACTIVITY_KEY);
}

export function incrementJobsViewedToday(sourceUrl?: string): DailyCountByDay {
  const normalizedUrl = String(sourceUrl ?? '').trim();
  const dayKey = getLocalDateKey();

  if (!normalizedUrl) {
    const updated = incrementLocalDailyActivity(JOBS_VIEWED_DAILY_ACTIVITY_KEY, 1);
    setDailyScoreBreakdownForDay(dayKey, { jobsViewed: updated[dayKey] ?? 0 });
    return updated;
  }

  const urlEntries = readDailyUrlEntries(JOBS_VIEWED_DAILY_URLS_KEY);
  const urlsForDay = urlEntries[dayKey] ?? [];
  if (urlsForDay.includes(normalizedUrl)) {
    const current = loadJobsViewedDailyActivity();
    setDailyScoreBreakdownForDay(dayKey, { jobsViewed: current[dayKey] ?? 0 });
    return current;
  }

  saveDailyUrlEntries(JOBS_VIEWED_DAILY_URLS_KEY, {
    ...urlEntries,
    [dayKey]: [...urlsForDay, normalizedUrl],
  });

  const updated = incrementLocalDailyActivity(JOBS_VIEWED_DAILY_ACTIVITY_KEY, 1);
  setDailyScoreBreakdownForDay(dayKey, { jobsViewed: updated[dayKey] ?? 0 });
  return updated;
}

export function loadCommentsWrittenDailyActivity(): DailyCountByDay {
  return readDailyActivityFromLocalStorage(COMMENTS_WRITTEN_DAILY_ACTIVITY_KEY);
}

export function loadUserCreatedJobsDailyActivity(): DailyCountByDay {
  return readDailyActivityFromLocalStorage(USER_CREATED_JOBS_DAILY_ACTIVITY_KEY);
}

export function incrementCommentsWrittenToday(points = 1): DailyCountByDay {
  const dayKey = getLocalDateKey();
  const updated = incrementLocalDailyActivity(COMMENTS_WRITTEN_DAILY_ACTIVITY_KEY, points);
  setDailyScoreBreakdownForDay(dayKey, { commentsWritten: updated[dayKey] ?? 0 });
  return updated;
}

export function incrementUserCreatedJobsToday(points = 1): DailyCountByDay {
  const dayKey = getLocalDateKey();
  const updated = incrementLocalDailyActivity(USER_CREATED_JOBS_DAILY_ACTIVITY_KEY, points);
  setDailyScoreBreakdownForDay(dayKey, { userCreatedJobs: updated[dayKey] ?? 0 });
  return updated;
}

export function loadDailyScoreBreakdownByDay(): DailyScoreBreakdownByDay {
  const breakdown = readDailyScoreBreakdown();
  const pointsByDay = loadUserNotesDailyActivity();
  const jobsViewedByDay = loadJobsViewedDailyActivity();
  const commentsWrittenByDay = loadCommentsWrittenDailyActivity();
  const userCreatedJobsByDay = loadUserCreatedJobsDailyActivity();

  const allDays = new Set<string>([
    ...Object.keys(breakdown),
    ...Object.keys(pointsByDay),
    ...Object.keys(jobsViewedByDay),
    ...Object.keys(commentsWrittenByDay),
    ...Object.keys(userCreatedJobsByDay),
  ]);

  const merged: DailyScoreBreakdownByDay = {};
  for (const dayKey of allDays) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dayKey)) {
      continue;
    }

    const existing = breakdown[dayKey] ?? { points: 0, jobsViewed: 0, commentsWritten: 0, userCreatedJobs: 0 };
    const points = Number.isFinite(Number(pointsByDay[dayKey]))
      ? Math.max(0, Math.floor(Number(pointsByDay[dayKey])))
      : existing.points;
    const jobsViewed = Number.isFinite(Number(jobsViewedByDay[dayKey]))
      ? Math.max(0, Math.floor(Number(jobsViewedByDay[dayKey])))
      : existing.jobsViewed;
    const commentsWritten = Number.isFinite(Number(commentsWrittenByDay[dayKey]))
      ? Math.max(0, Math.floor(Number(commentsWrittenByDay[dayKey])))
      : existing.commentsWritten;
    const userCreatedJobs = Number.isFinite(Number(userCreatedJobsByDay[dayKey]))
      ? Math.max(0, Math.floor(Number(userCreatedJobsByDay[dayKey])))
      : existing.userCreatedJobs;

    if (points > 0 || jobsViewed > 0 || commentsWritten > 0 || userCreatedJobs > 0) {
      merged[dayKey] = { points, jobsViewed, commentsWritten, userCreatedJobs };
    }
  }

  return saveDailyScoreBreakdown(merged);
}

function readNoteMap(cacheKey: string): Record<string, UserJobNote> {
  if (typeof window === 'undefined') {
    return {};
  }

  try {
    const raw = window.localStorage.getItem(cacheKey);
    if (!raw) {
      return {};
    }

    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {};
    }

    const entries = Object.entries(parsed as Record<string, UserJobNote>);
    const normalized: Record<string, UserJobNote> = {};
    for (const [key, value] of entries) {
      const noteText = String(value?.notes ?? '');
      const scoreRaw = value?.userScore;
      const score = Number.isFinite(Number(scoreRaw)) ? Number(scoreRaw) : null;
      const normalizedKey = String(key ?? '').trim();
      if (!normalizedKey) {
        continue;
      }
      normalized[normalizedKey] = {
        notes: noteText,
        userScore: score,
      };
    }

    return normalized;
  } catch {
    return {};
  }
}

function writeNoteMap(cacheKey: string, data: Record<string, UserJobNote>): void {
  if (typeof window === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(cacheKey, JSON.stringify(data));
  } catch {
    // Storage quota exceeded or unavailable; fail silently.
  }
}

function migrateLegacyJobNotesIfNeeded(): void {
  if (typeof window === 'undefined') {
    return;
  }

  const existingJobNotes = window.localStorage.getItem(USER_JOB_NOTES_KEY);
  if (existingJobNotes) {
    return;
  }

  const legacy = readNoteMap(LEGACY_USER_NOTES_KEY);
  if (Object.keys(legacy).length > 0) {
    writeNoteMap(USER_JOB_NOTES_KEY, legacy);
  }
}

/** Load all saved user notes from localStorage. */
export function loadAllUserNotes(): UserNotesState {
  migrateLegacyJobNotesIfNeeded();
  return {
    perJob: readNoteMap(USER_JOB_NOTES_KEY),
    perCompany: readNoteMap(USER_COMPANY_NOTES_KEY),
  };
}

/**
 * Save (or overwrite) the note for a single job identified by source_url.
 * Returns the updated full notes state.
 */
export function saveUserNote(
  sourceUrl: string,
  note: UserJobNote,
): UserNotesState {
  const all = loadAllUserNotes();
  const key = String(sourceUrl ?? '').trim();
  if (!key) {
    return all;
  }
  const updatedPerJob = { ...all.perJob, [key]: note };
  writeNoteMap(USER_JOB_NOTES_KEY, updatedPerJob);
  return {
    perJob: updatedPerJob,
    perCompany: all.perCompany,
  };
}

/**
 * Remove the note for a single job.
 * Returns the updated full notes state.
 */
export function deleteUserNote(
  sourceUrl: string,
): UserNotesState {
  const all = loadAllUserNotes();
  const key = String(sourceUrl ?? '').trim();
  if (!key) {
    return all;
  }
  const { [key]: _removed, ...updatedPerJob } = all.perJob;
  writeNoteMap(USER_JOB_NOTES_KEY, updatedPerJob);
  return {
    perJob: updatedPerJob,
    perCompany: all.perCompany,
  };
}

/**
 * Save (or overwrite) the note for a company name.
 * Returns the updated full notes state.
 */
export function saveCompanyNote(
  companyName: string,
  note: UserJobNote,
): UserNotesState {
  const all = loadAllUserNotes();
  const key = normalizeCompanyKey(companyName);
  if (!key) {
    return all;
  }
  const updatedPerCompany = { ...all.perCompany, [key]: note };
  writeNoteMap(USER_COMPANY_NOTES_KEY, updatedPerCompany);
  return {
    perJob: all.perJob,
    perCompany: updatedPerCompany,
  };
}

/**
 * Remove the note for a single company.
 * Returns the updated full notes state.
 */
export function deleteCompanyNote(
  companyName: string,
): UserNotesState {
  const all = loadAllUserNotes();
  const key = normalizeCompanyKey(companyName);
  if (!key) {
    return all;
  }
  const { [key]: _removed, ...updatedPerCompany } = all.perCompany;
  writeNoteMap(USER_COMPANY_NOTES_KEY, updatedPerCompany);
  return {
    perJob: all.perJob,
    perCompany: updatedPerCompany,
  };
}

function toFiniteOrFallback(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function toUserRatingMode(value: unknown, legacySortByUserRating: unknown): UserRatingMode {
  if (value === 'none' || value === 'sort' || value === 'ratedOnly' || value === 'hideRated') {
    return value;
  }

  return Boolean(legacySortByUserRating) ? 'sort' : 'none';
}

export function loadClientSearchSettings(): ClientSearchSettings {
  if (typeof window === 'undefined') {
    return { ...DEFAULT_CLIENT_SEARCH_SETTINGS };
  }

  try {
    const raw = window.localStorage.getItem(CLIENT_SEARCH_SETTINGS_KEY);
    if (!raw) {
      return { ...DEFAULT_CLIENT_SEARCH_SETTINGS };
    }

    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ...DEFAULT_CLIENT_SEARCH_SETTINGS };
    }

    const data = parsed as Partial<ClientSearchSettings>;
    const parsedWeights = (data.scoreWeights && typeof data.scoreWeights === 'object')
      ? data.scoreWeights
      : DEFAULT_CLIENT_SEARCH_SETTINGS.scoreWeights;
    // Settings saved before salary's default became 0.5 (2026-10-17) hold the old default, 0: read it as the new one. Saves
    // since carry WEIGHTS_VERSION, so a 0 chosen after that stays 0.
    const savedSalary = toFiniteOrFallback((parsedWeights as Record<string, unknown>).salary, DEFAULT_CLIENT_SEARCH_SETTINGS.scoreWeights.salary);
    const savedVersion = Number((data as Record<string, unknown>).weightsVersion ?? 1);
    // Settings saved before version 5 hold salary's old default, 0.5, which is now the built-in base: read it as the new default (1).
    const salary = (savedVersion < 2 && savedSalary === 0) || (savedVersion < 5 && savedSalary === 0.5)
      ? DEFAULT_CLIENT_SEARCH_SETTINGS.scoreWeights.salary
      : savedSalary;

    return {
      query: String(data.query ?? ''),
      locationText: String(data.locationText ?? ''),
      resumeText: String(data.resumeText ?? ''),
      uploadedResumeName: String(data.uploadedResumeName ?? ''),
      resumeMatchingEnabled: data.resumeMatchingEnabled === undefined ? true : Boolean(data.resumeMatchingEnabled),
      userRatingMode: toUserRatingMode((data as Record<string, unknown>).userRatingMode, (data as Record<string, unknown>).sortByUserRating),
      includeRemoteJobs: data.includeRemoteJobs === undefined ? true : Boolean(data.includeRemoteJobs),
      includeInPersonJobs: data.includeInPersonJobs === undefined ? true : Boolean(data.includeInPersonJobs),
      includeHybridJobs: data.includeHybridJobs === undefined ? true : Boolean(data.includeHybridJobs),
      seniority: SENIORITY_VALUES.includes(String((data as Record<string, unknown>).seniority)) ? String((data as Record<string, unknown>).seniority) : null,
      middlemen: toMiddlemanFilter((data as Record<string, unknown>).middlemen),
      hideApplied: Boolean((data as Record<string, unknown>).hideApplied),
      hideTagColors: Array.isArray((data as Record<string, unknown>).hideTagColors)
        ? ((data as Record<string, unknown>).hideTagColors as unknown[]).filter((c): c is CompanyTagColor => COMPANY_TAG_COLORS.includes(c as CompanyTagColor))
        : [],
      scoreWeights: {
        // Saved while the résumé's default was 2x (version 3, 2026-10-17 to 2026-10-19): that default, 2, reads as today's 1.
        resume: (() => {
          const saved = toFiniteOrFallback((parsedWeights as Record<string, unknown>).resume, DEFAULT_CLIENT_SEARCH_SETTINGS.scoreWeights.resume);
          return savedVersion === 3 && saved === 2 ? DEFAULT_CLIENT_SEARCH_SETTINGS.scoreWeights.resume : saved;
        })(),
        impact: toFiniteOrFallback((parsedWeights as Record<string, unknown>).impact, 1),
        location: toFiniteOrFallback((parsedWeights as Record<string, unknown>).location, 1),
        fresh: toFiniteOrFallback((parsedWeights as Record<string, unknown>).fresh, 1),
        audit: toFiniteOrFallback((parsedWeights as Record<string, unknown>).audit, 1),
        qualityOfLife: toFiniteOrFallback((parsedWeights as Record<string, unknown>).qualityOfLife, 1),
        salary,
      },
    };
  } catch {
    return { ...DEFAULT_CLIENT_SEARCH_SETTINGS };
  }
}

export function saveClientSearchSettings(settings: ClientSearchSettings): void {
  if (typeof window === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(CLIENT_SEARCH_SETTINGS_KEY, JSON.stringify({ ...settings, weightsVersion: WEIGHTS_VERSION }));
  } catch {
    // Storage quota exceeded or unavailable; fail silently.
  }
}

function xmlEscape(value: string): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function parseXmlBoolean(value: string | null | undefined, fallback: boolean): boolean {
  if (value == null) {
    return fallback;
  }

  const normalized = String(value).trim().toLowerCase();
  if (normalized === 'true' || normalized === '1' || normalized === 'yes') {
    return true;
  }
  if (normalized === 'false' || normalized === '0' || normalized === 'no') {
    return false;
  }

  return fallback;
}

function normalizeDayKey(value: string | null | undefined): string {
  const day = String(value ?? '').trim();
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : '';
}

export function exportAllLocalDataAsXml(): string {
  const settings = loadClientSearchSettings();
  const savedJobIds = loadSavedJobIds();
  const jobStatusesByUrl = loadJobStatusesByUrl();
  const notes = loadAllUserNotes();
  const companyColorTagsByCompany = loadCompanyColorTagsByCompany();
  const dailyPointsByDay = loadUserNotesDailyActivity();
  const jobsViewedByDay = loadJobsViewedDailyActivity();
  const commentsWrittenByDay = loadCommentsWrittenDailyActivity();
  const userCreatedJobsByDay = loadUserCreatedJobsDailyActivity();
  const dailyScoreBreakdownByDay = loadDailyScoreBreakdownByDay();
  const addedJobs = loadAddedJobs();

  const lines: string[] = [];
  lines.push('<?xml version="1.0" encoding="UTF-8"?>');
  lines.push(`<jobFinderBackup version="1" exportedAt="${xmlEscape(new Date().toISOString())}">`);
  lines.push(`  <searchSettings includeRemoteJobs="${settings.includeRemoteJobs ? 'true' : 'false'}" includeInPersonJobs="${settings.includeInPersonJobs !== false ? 'true' : 'false'}" userRatingMode="${xmlEscape(settings.userRatingMode)}">`);
  lines.push(`    <query>${xmlEscape(settings.query)}</query>`);
  lines.push(`    <locationText>${xmlEscape(settings.locationText)}</locationText>`);
  lines.push(`    <resumeText>${xmlEscape(settings.resumeText)}</resumeText>`);
  lines.push(`    <uploadedResumeName>${xmlEscape(settings.uploadedResumeName)}</uploadedResumeName>`);
  lines.push(`    <resumeMatchingEnabled>${settings.resumeMatchingEnabled === false ? 'false' : 'true'}</resumeMatchingEnabled>`);
  lines.push(
    `    <scoreWeights resume="${settings.scoreWeights.resume}" impact="${settings.scoreWeights.impact}" location="${settings.scoreWeights.location}" fresh="${settings.scoreWeights.fresh}" audit="${settings.scoreWeights.audit}" qualityOfLife="${settings.scoreWeights.qualityOfLife}" salary="${settings.scoreWeights.salary}" />`,
  );
  lines.push('  </searchSettings>');

  lines.push('  <savedJobs>');
  for (const jobId of savedJobIds) {
    lines.push(`    <job id="${xmlEscape(jobId)}" />`);
  }
  lines.push('  </savedJobs>');

  lines.push('  <jobStatuses>');
  for (const [sourceUrl, record] of Object.entries(jobStatusesByUrl)) {
    lines.push(
      `    <job sourceUrl="${xmlEscape(sourceUrl)}" currentStatus="${xmlEscape(record.currentStatus)}">`,
    );
    for (const entry of record.history) {
      lines.push(
        `      <entry changedAt="${xmlEscape(entry.changedAt)}" beforeStatus="${xmlEscape(entry.beforeStatus)}" afterStatus="${xmlEscape(entry.afterStatus)}" />`,
      );
    }
    lines.push('    </job>');
  }
  lines.push('  </jobStatuses>');

  lines.push('  <userNotes>');
  lines.push('    <jobNotes>');
  for (const [sourceUrl, note] of Object.entries(notes.perJob)) {
    const scoreAttr = note.userScore === null || !Number.isFinite(note.userScore)
      ? ''
      : String(note.userScore);
    lines.push(
      `      <note sourceUrl="${xmlEscape(sourceUrl)}" userScore="${xmlEscape(scoreAttr)}">${xmlEscape(String(note.notes ?? ''))}</note>`,
    );
  }
  lines.push('    </jobNotes>');

  lines.push('    <companyNotes>');
  for (const [companyName, note] of Object.entries(notes.perCompany)) {
    const scoreAttr = note.userScore === null || !Number.isFinite(note.userScore)
      ? ''
      : String(note.userScore);
    lines.push(
      `      <note companyName="${xmlEscape(companyName)}" userScore="${xmlEscape(scoreAttr)}">${xmlEscape(String(note.notes ?? ''))}</note>`,
    );
  }
  lines.push('    </companyNotes>');
  lines.push('  </userNotes>');

  lines.push('  <companyColorTags>');
  for (const [companyName, colors] of Object.entries(companyColorTagsByCompany)) {
    lines.push(
      `    <company name="${xmlEscape(companyName)}" colors="${xmlEscape(colors.join(','))}" />`,
    );
  }
  lines.push('  </companyColorTags>');

  lines.push('  <addedJobs>');
  for (const addedJob of addedJobs) {
    const scoreAttr = addedJob.userScore === null || !Number.isFinite(addedJob.userScore)
      ? ''
      : String(addedJob.userScore);
    lines.push(
      `    <job id="${xmlEscape(addedJob.id)}" name="${xmlEscape(addedJob.name)}" companyName="${xmlEscape(addedJob.companyName)}" location="${xmlEscape(addedJob.location)}" remote="${xmlEscape(addedJob.remote)}" type="${xmlEscape(addedJob.type)}" sourceUrl="${xmlEscape(addedJob.sourceUrl)}" posted="${xmlEscape(addedJob.posted)}" userScore="${xmlEscape(scoreAttr)}">${xmlEscape(addedJob.description)}</job>`,
    );
  }
  lines.push('  </addedJobs>');

  lines.push('  <dailyScores>');
  lines.push('    <scorePoints>');
  for (const [day, value] of Object.entries(dailyPointsByDay)) {
    lines.push(`      <day date="${xmlEscape(day)}" value="${Math.max(0, Math.floor(Number(value ?? 0)))}" />`);
  }
  lines.push('    </scorePoints>');

  lines.push('    <jobsViewed>');
  for (const [day, value] of Object.entries(jobsViewedByDay)) {
    lines.push(`      <day date="${xmlEscape(day)}" value="${Math.max(0, Math.floor(Number(value ?? 0)))}" />`);
  }
  lines.push('    </jobsViewed>');

  lines.push('    <commentsWritten>');
  for (const [day, value] of Object.entries(commentsWrittenByDay)) {
    lines.push(`      <day date="${xmlEscape(day)}" value="${Math.max(0, Math.floor(Number(value ?? 0)))}" />`);
  }
  lines.push('    </commentsWritten>');

  lines.push('    <userCreatedJobs>');
  for (const [day, value] of Object.entries(userCreatedJobsByDay)) {
    lines.push(`      <day date="${xmlEscape(day)}" value="${Math.max(0, Math.floor(Number(value ?? 0)))}" />`);
  }
  lines.push('    </userCreatedJobs>');

  lines.push('    <scoreBreakdown>');
  for (const [day, value] of Object.entries(dailyScoreBreakdownByDay)) {
    lines.push(
      `      <day date="${xmlEscape(day)}" points="${Math.max(0, Math.floor(Number(value.points ?? 0)))}" jobsViewed="${Math.max(0, Math.floor(Number(value.jobsViewed ?? 0)))}" commentsWritten="${Math.max(0, Math.floor(Number(value.commentsWritten ?? 0)))}" userCreatedJobs="${Math.max(0, Math.floor(Number(value.userCreatedJobs ?? 0)))}" />`,
    );
  }
  lines.push('    </scoreBreakdown>');
  lines.push('  </dailyScores>');
  lines.push('</jobFinderBackup>');

  return `${lines.join('\n')}\n`;
}

export function importAllLocalDataFromXml(xmlText: string): { ok: boolean; message: string } {
  if (typeof window === 'undefined') {
    return { ok: false, message: 'Import is only available in the browser.' };
  }

  try {
    const parser = new DOMParser();
    const documentXml = parser.parseFromString(String(xmlText ?? ''), 'application/xml');
    if (documentXml.querySelector('parsererror')) {
      return { ok: false, message: 'Invalid XML file format.' };
    }

    const root = documentXml.documentElement;
    if (!root || root.nodeName !== 'jobFinderBackup') {
      return { ok: false, message: 'Unsupported backup XML. Missing jobFinderBackup root.' };
    }

    const searchSettingsNode = root.querySelector('searchSettings');
    const scoreWeightsNode = searchSettingsNode?.querySelector('scoreWeights');
    const currentSettings = loadClientSearchSettings();
    const importedSettings: ClientSearchSettings = {
      query: String(searchSettingsNode?.querySelector('query')?.textContent ?? currentSettings.query),
      locationText: String(searchSettingsNode?.querySelector('locationText')?.textContent ?? currentSettings.locationText),
      resumeText: String(searchSettingsNode?.querySelector('resumeText')?.textContent ?? currentSettings.resumeText),
      uploadedResumeName: String(searchSettingsNode?.querySelector('uploadedResumeName')?.textContent ?? currentSettings.uploadedResumeName),
      resumeMatchingEnabled: parseXmlBoolean(searchSettingsNode?.querySelector('resumeMatchingEnabled')?.textContent, currentSettings.resumeMatchingEnabled !== false),
      userRatingMode: toUserRatingMode(searchSettingsNode?.getAttribute('userRatingMode'), currentSettings.userRatingMode === 'sort'),
      includeRemoteJobs: parseXmlBoolean(searchSettingsNode?.getAttribute('includeRemoteJobs'), currentSettings.includeRemoteJobs),
      includeInPersonJobs: parseXmlBoolean(searchSettingsNode?.getAttribute('includeInPersonJobs'), currentSettings.includeInPersonJobs !== false),
      hideApplied: parseXmlBoolean(searchSettingsNode?.getAttribute('hideApplied'), currentSettings.hideApplied),
      hideTagColors: currentSettings.hideTagColors,
      scoreWeights: {
        resume: toFiniteOrFallback(scoreWeightsNode?.getAttribute('resume'), currentSettings.scoreWeights.resume),
        impact: toFiniteOrFallback(scoreWeightsNode?.getAttribute('impact'), currentSettings.scoreWeights.impact),
        location: toFiniteOrFallback(scoreWeightsNode?.getAttribute('location'), currentSettings.scoreWeights.location),
        fresh: toFiniteOrFallback(scoreWeightsNode?.getAttribute('fresh'), currentSettings.scoreWeights.fresh),
        audit: toFiniteOrFallback(scoreWeightsNode?.getAttribute('audit'), currentSettings.scoreWeights.audit),
        qualityOfLife: toFiniteOrFallback(scoreWeightsNode?.getAttribute('qualityOfLife'), currentSettings.scoreWeights.qualityOfLife),
        salary: toFiniteOrFallback(scoreWeightsNode?.getAttribute('salary'), currentSettings.scoreWeights.salary),
      },
    };

    const importedSavedJobIds = normalizeSavedJobIds(
      Array.from(root.querySelectorAll('savedJobs > job'))
        .map((jobNode) => jobNode.getAttribute('id') ?? jobNode.getAttribute('sourceUrl')),
    );
    const legacyHighlightedJobNode = root.querySelector('highlightedJob');
    const legacyHighlightedJobUrl = normalizeHighlightedJobUrl(legacyHighlightedJobNode?.getAttribute('sourceUrl'));

    const importedJobStatusesByUrl: JobStatusesByUrl = {};
    for (const jobNode of Array.from(root.querySelectorAll('jobStatuses > job'))) {
      const sourceUrl = String(jobNode.getAttribute('sourceUrl') ?? '').trim();
      if (!sourceUrl) {
        continue;
      }

      const currentStatus = normalizeJobStatus(jobNode.getAttribute('currentStatus'));
      const history = Array.from(jobNode.querySelectorAll('entry'))
        .map((entryNode) => normalizeJobStatusHistoryEntry({
          changedAt: entryNode.getAttribute('changedAt'),
          beforeStatus: entryNode.getAttribute('beforeStatus'),
          afterStatus: entryNode.getAttribute('afterStatus'),
        }))
        .filter((entry): entry is JobStatusHistoryEntry => entry !== null);

      if (currentStatus === 'none' && history.length === 0) {
        continue;
      }

      importedJobStatusesByUrl[sourceUrl] = {
        currentStatus,
        history,
      };
    }

    const importedJobNotes: Record<string, UserJobNote> = {};
    for (const noteNode of Array.from(root.querySelectorAll('userNotes > jobNotes > note'))) {
      const sourceUrl = String(noteNode.getAttribute('sourceUrl') ?? '').trim();
      if (!sourceUrl) {
        continue;
      }

      const scoreValue = Number(noteNode.getAttribute('userScore'));
      importedJobNotes[sourceUrl] = {
        notes: String(noteNode.textContent ?? ''),
        userScore: Number.isFinite(scoreValue) ? scoreValue : null,
      };
    }

    const importedCompanyNotes: Record<string, UserJobNote> = {};
    for (const noteNode of Array.from(root.querySelectorAll('userNotes > companyNotes > note'))) {
      const companyName = normalizeCompanyKey(String(noteNode.getAttribute('companyName') ?? ''));
      if (!companyName) {
        continue;
      }

      const scoreValue = Number(noteNode.getAttribute('userScore'));
      importedCompanyNotes[companyName] = {
        notes: String(noteNode.textContent ?? ''),
        userScore: Number.isFinite(scoreValue) ? scoreValue : null,
      };
    }

    const importedCompanyColorTagsByCompany: CompanyColorTagsByCompany = {};
    for (const companyNode of Array.from(root.querySelectorAll('companyColorTags > company'))) {
      const companyName = normalizeCompanyKey(String(companyNode.getAttribute('name') ?? ''));
      if (!companyName) {
        continue;
      }

      const rawColors = String(companyNode.getAttribute('colors') ?? '');
      const colors = normalizeCompanyTagColorList(
        rawColors
          .split(',')
          .map((entry) => entry.trim())
          .filter((entry) => entry.length > 0),
      );

      if (colors.length > 0) {
        importedCompanyColorTagsByCompany[companyName] = colors;
      }
    }

    const importedDailyPointsByDay: DailyCountByDay = {};
    for (const dayNode of Array.from(root.querySelectorAll('dailyScores > scorePoints > day'))) {
      const dayKey = normalizeDayKey(dayNode.getAttribute('date'));
      if (!dayKey) {
        continue;
      }
      importedDailyPointsByDay[dayKey] = Math.max(0, Math.floor(Number(dayNode.getAttribute('value') ?? 0)));
    }

    const importedJobsViewedByDay: DailyCountByDay = {};
    for (const dayNode of Array.from(root.querySelectorAll('dailyScores > jobsViewed > day'))) {
      const dayKey = normalizeDayKey(dayNode.getAttribute('date'));
      if (!dayKey) {
        continue;
      }
      importedJobsViewedByDay[dayKey] = Math.max(0, Math.floor(Number(dayNode.getAttribute('value') ?? 0)));
    }

    const importedCommentsWrittenByDay: DailyCountByDay = {};
    for (const dayNode of Array.from(root.querySelectorAll('dailyScores > commentsWritten > day'))) {
      const dayKey = normalizeDayKey(dayNode.getAttribute('date'));
      if (!dayKey) {
        continue;
      }
      importedCommentsWrittenByDay[dayKey] = Math.max(0, Math.floor(Number(dayNode.getAttribute('value') ?? 0)));
    }

    const importedUserCreatedJobsByDay: DailyCountByDay = {};
    for (const dayNode of Array.from(root.querySelectorAll('dailyScores > userCreatedJobs > day'))) {
      const dayKey = normalizeDayKey(dayNode.getAttribute('date'));
      if (!dayKey) {
        continue;
      }
      importedUserCreatedJobsByDay[dayKey] = Math.max(0, Math.floor(Number(dayNode.getAttribute('value') ?? 0)));
    }

    const importedBreakdownByDay: DailyScoreBreakdownByDay = {};
    for (const dayNode of Array.from(root.querySelectorAll('dailyScores > scoreBreakdown > day'))) {
      const dayKey = normalizeDayKey(dayNode.getAttribute('date'));
      if (!dayKey) {
        continue;
      }

      importedBreakdownByDay[dayKey] = {
        points: Math.max(0, Math.floor(Number(dayNode.getAttribute('points') ?? 0))),
        jobsViewed: Math.max(0, Math.floor(Number(dayNode.getAttribute('jobsViewed') ?? 0))),
        commentsWritten: Math.max(0, Math.floor(Number(dayNode.getAttribute('commentsWritten') ?? 0))),
        userCreatedJobs: Math.max(0, Math.floor(Number(dayNode.getAttribute('userCreatedJobs') ?? 0))),
      };
    }

    const importedAddedJobs: AddedLocalJob[] = [];
    for (const jobNode of Array.from(root.querySelectorAll('addedJobs > job'))) {
      const sourceUrl = String(jobNode.getAttribute('sourceUrl') ?? '').trim();
      const name = String(jobNode.getAttribute('name') ?? '').trim();
      const companyName = String(jobNode.getAttribute('companyName') ?? '').trim();
      if (!sourceUrl || !name || !companyName) {
        continue;
      }

      importedAddedJobs.push({
        id: String(jobNode.getAttribute('id') ?? '').trim() || `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
        name,
        companyName,
        location: String(jobNode.getAttribute('location') ?? 'Unknown').trim() || 'Unknown',
        remote: String(jobNode.getAttribute('remote') ?? 'Unknown').trim() || 'Unknown',
        type: String(jobNode.getAttribute('type') ?? 'Unknown').trim() || 'Unknown',
        sourceUrl,
        posted: String(jobNode.getAttribute('posted') ?? '').trim() || new Date().toISOString(),
        description: String(jobNode.textContent ?? '').trim(),
        userScore: normalizeAddedJobUserScore(jobNode.getAttribute('userScore')),
      });
    }

    saveClientSearchSettings(importedSettings);
    writeNoteMap(USER_JOB_NOTES_KEY, importedJobNotes);
    writeNoteMap(USER_COMPANY_NOTES_KEY, importedCompanyNotes);
    saveCompanyColorTagsByCompany(importedCompanyColorTagsByCompany);
    saveUserNotesDailyActivity(importedDailyPointsByDay);
    saveDailyActivityToLocalStorage(JOBS_VIEWED_DAILY_ACTIVITY_KEY, importedJobsViewedByDay);
    saveDailyActivityToLocalStorage(COMMENTS_WRITTEN_DAILY_ACTIVITY_KEY, importedCommentsWrittenByDay);
    saveDailyActivityToLocalStorage(USER_CREATED_JOBS_DAILY_ACTIVITY_KEY, importedUserCreatedJobsByDay);
    saveDailyScoreBreakdown(importedBreakdownByDay);
    saveAddedJobs(importedAddedJobs);
    saveSavedJobIds(importedSavedJobIds.length > 0 ? importedSavedJobIds : legacyHighlightedJobUrl ? [legacyHighlightedJobUrl] : []);
    saveJobStatusesByUrl(importedJobStatusesByUrl);

    return {
      ok: true,
      message: `Imported XML backup successfully (${Object.keys(importedJobNotes).length} job notes, ${Object.keys(importedCompanyNotes).length} company notes, ${Object.keys(importedCompanyColorTagsByCompany).length} tagged companies, ${importedAddedJobs.length} added jobs, ${Object.keys(importedJobStatusesByUrl).length} job statuses).`,
    };
  } catch (error) {
    return {
      ok: false,
      message: `Failed to import XML backup: ${String(error)}`,
    };
  }
}
