import { useEffect, useMemo, useRef, useState } from 'react'
import './App.css'
import './redesign.css'
import JobTile from './JobTile'
import EmployerTile, { type RankedEmployerWrapper } from './EmployerTile'
import Pagination from './Pagination'
import SearchTextEntry, { type SearchModifier } from './SearchTextEntry'
import LocationPopover from './LocationPopover'
import { type ScoreWeights } from './ScoreWeightSliders'
import { snapScoreWeights } from './priorityLevels'
import ScoredCoveragePopover from './ScoredCoveragePopover'
import { DEFAULT_SCORE_WEIGHTS, SLIDERS } from './scoreWeightDefaults'
import { EMPLOYER_IMPACT_CATEGORIES, EMPLOYER_IMPACT_CATEGORY_SYMBOLS, type EmployerImpactCategory } from './EmployerImpactCategory'
import Sidebar, { SENIORITY_OPTIONS } from './Sidebar'
import { MIDDLEMAN_OPTIONS, TAG_COLOR_LABELS, workArrangementLabel } from './filterLabels'
import Icon from './Icon'
import BrandLeaf from './BrandLeaf'
import { extractTextFromFile, resumeReadNotice } from './ResumeReader'
import ResumePopover from './ResumePopover'
import DiscoverSetupBanners from './DiscoverSetupBanners'
import BulkAuditButton from './AuditAllButton'
import GlobalAIButton from './GlobalAIButton'
import { type JobDistributionMeta } from './JobDistributionGraph'
import SearchLoadingBar from './SearchLoadingBar'
import DailyScoreHud from './DailyScoreHud'
import GenericPopover from './GenericPopover'
import ReportDialogHost from './ReportDialog'
import { socket } from './socket'
import { SitePageOverlay } from './SitePages'
import { useSitePage } from './sitePageRoute'
import { useScoreMatrix } from './scoreMatrixRoute'
import { ScoreMatrixOverlay } from './ScoreMatrixPanel'
import { SCORING_DISCLAIMER } from './scoringDisclaimer'
import { type TagCloudEntry } from './TagCloudPanel'
import ActionsMenu from './ActionsMenu'
import UserNotesStatsPanel from './UserNotesStatsPanel'
import { loadSalaryBand, loadSalaryModel, salaryBandLabel, saveSalaryBand, saveSalaryModel, type SalaryBand, type SalaryModel } from './salaryBand'
import { SalaryAgreementHost } from './salaryAgreement'
import PriorityToggles from './PriorityToggles'
import ScoreWeightSliders from './ScoreWeightSliders'
import SalaryPanel from './SalaryPanel'
import { ChoiceList } from './ModifierPopover'
import './PriorityToggles.css'
import { weightTags } from './prioritySwitches'
import {
  loadAddedJobs,
  saveAddedJobs,
  loadAllUserNotes,
  loadJobStatusesByUrl,
  loadJobStatusesByCompany,
  loadUserNotesDailyActivity,
  loadJobsViewedDailyActivity,
  loadCommentsWrittenDailyActivity,
  loadUserCreatedJobsDailyActivity,
  loadDailyScoreBreakdownByDay,
  loadClientSearchSettings,
  exportAllLocalDataAsXml,
  importAllLocalDataFromXml,
  saveClientSearchSettings,
  saveUserNote,
  deleteUserNote,
  saveCompanyNote,
  deleteCompanyNote,
  incrementUserNotesAddedToday,
  incrementJobsViewedToday,
  incrementCommentsWrittenToday,
  incrementUserCreatedJobsToday,
  loadCompanyColorTagsByCompany,
  loadSavedJobIds,
  loadSavedJobIdsWithScoredJobs,
  loadSavedEmployers,
  loadInteractedJobWrappers,
  loadPrioritizedEmployerImpactCategory,
  savePrioritizedEmployerImpactCategory,
  type AddedJobDraft,
  type AddedLocalJob,
  type CompanyTagColor,
  type DailyScoreBreakdownByDay,
  type JobStatus,
  type JobStatusesByCompany,
  type MiddlemanFilter,
  type UserJobNote,
  type UserRatingMode,
  saveCompanyColorTags,
  saveSavedJobIds,
  saveSavedEmployers,
  saveInteractedJobWrappers,
  setJobStatusByCompany,
  migrateJobStatusesToCompany,
} from './ClientSaveLoad'
import './CategoryTheme.css' // last, so its colours win over the components' own (round 12)

type SearchCommand = 'AIAuditAllJobsInThisSearch'
type AppRoute = 'jobs' | 'saved' | 'scored' | 'hidden' | 'companies' | 'saved-employers'

const EMPTY_ROUTE_QUERIES: Record<AppRoute, string> = {
  jobs: '',
  saved: '',
  scored: '',
  hidden: '',
  companies: '',
  'saved-employers': '',
}

const ROUTE_TITLES: Record<AppRoute, string> = {
  jobs: 'Highest Match Score',
  saved: 'Saved Jobs',
  scored: 'User Scored Jobs',
  hidden: 'Hidden Jobs',
  companies: 'Employers',
  'saved-employers': 'Saved Employers',
}

interface ClientSearchPayload {
  query: string
  /** 2026-10-15: keep only jobs whose pay (posted, else estimated) is in this band (salaryBand.ts). */
  salaryBand?: SalaryBand
  resumeText: string
  locationText: string
  promptVersionFilter?: string
  includeRemoteJobs: boolean
  includeInPersonJobs: boolean
  includeHybridJobs: boolean
  /** Jobs whose posting has closed (their page is gone): left out unless the menu's "Show closed jobs" is on. */
  includeClosedJobs?: boolean
  /** The sidebar's seniority filter: only jobs at this level (server searchIndex/seniority.ts). */
  seniority?: string[]
  /** The sidebar's staffing agency and job board filter; absent for the default (show them). */
  middlemen?: MiddlemanFilter
  userRatingMode: UserRatingMode
  userRatings?: {
    jobRatingsByUrl: Record<string, number>
    companyRatingsByName: Record<string, number>
  }
  userRatingFilter?: {
    ratedJobUrls: string[]
    ratedCompanies: string[]
  }
  start: number
  end: number
  scoreWeights: ScoreWeights
  hiddenJobUrls: string[]
  hiddenCompanies: string[]
  prioritizedEmployerImpactCategory?: EmployerImpactCategory | null
  addedJobs?: Array<{
    name: string
    company_name: string
    location: string
    remote: string
    type: string
    description: string
    source_url: string
    posted: string
  }>
  command?: SearchCommand
}

interface ServerDebugCoverageStats {
  withAuditScoreCount: number
  withAuditScorePct: number
  withAuditCompanyCount: number
  withAuditCompanyPct: number
  withImpactScoreCount: number
  withImpactScorePct: number
  withImpactCompanyCount: number
  withImpactCompanyPct: number
  withQolScoreCount: number
  withQolScorePct: number
  withQolCompanyCount: number
  withQolCompanyPct: number
  withClassificationCount: number
  withClassificationPct: number
  withClassificationCompanyCount: number
  withClassificationCompanyPct: number
  eligibleForBadgeCount: number
  eligibleForBadgePct: number
  eligibleForBadgeCompanyCount: number
  eligibleForBadgeCompanyPct: number
  missingDescriptionCount: number
  missingDescriptionPct: number
  missingDescriptionSources: Array<{
    label: string
    count: number
    pct: number
  }>
  geocodedCount: number
  geocodedPct: number
  scrapeLoad: {
    jobsFromCacheCount: number
    jobsFromCachePct: number
    jobsFromSourceCount: number
    jobsFromSourcePct: number
    cacheSources: Array<{
      label: string
      count: number
      pct: number
    }>
    sourceSources: Array<{
      label: string
      count: number
      pct: number
    }>
    urlCache: {
      totalLookups: number
      hits: number
      hitPct: number
      misses: number
      missPct: number
      hitSources: Array<{
        label: string
        count: number
        pct: number
      }>
      missSources: Array<{
        label: string
        count: number
        pct: number
      }>
    }
    scraperUrlTraversal: Array<{
      label: string
      plannedUrlCount: number | null
      actualUrlCount: number
      actualVsPlannedPct: number | null
      stopReason: string
    }>
  }
  sourceBreakdown: Array<{
    label: string
    count: number
    pct: number
  }>
  debugStatuses: Array<{
    label: string
    count: number
    pct: number
  }>
  aiOverall: {
    companyReviewsCount: number
    summaryLength: {
      overallAvgChars: number
      overallAvgWords: number
      auditAvgChars: number
      auditAvgWords: number
      impactAvgChars: number
      impactAvgWords: number
      qolAvgChars: number
      qolAvgWords: number
    }
    scores: {
      audit: {
        avg: number
        distribution: Array<{
          label: string
          start: number
          end: number
          count: number
          pct: number
        }>
      }
      impact: {
        avg: number
        distribution: Array<{
          label: string
          start: number
          end: number
          count: number
          pct: number
        }>
      }
      qol: {
        avg: number
        distribution: Array<{
          label: string
          start: number
          end: number
          count: number
          pct: number
        }>
      }
    }
  }
  employerConcentration: {
    totalEmployers: number
    totalJobs: number
    curvePoints: Array<{
      employerPct: number
      employerCount: number
      jobsPct: number
      jobCount: number
    }>
    topEmployers: Array<{
      rank: number
      companyName: string
      jobCount: number
      jobPct: number
      cumulativeJobsPct: number
    }>
  }
  cacheIo: {
    totalReadOps: number
    totalWriteOps: number
    totalCacheReadOps: number
    totalDatabaseReadOps: number
    rows: Array<{
      path: string
      kind: 'cache' | 'database'
      backend: string
      dbSourceFile: string
      readOps: number
      readHits: number
      readMisses: number
      writeOps: number
      hybridFlow: {
        dbReadHits: number
        dbReadMisses: number
        legacyReadHits: number
        dbHydrateWrites: number
        dbDirectWrites: number
      }
    }>
  }
  cacheDatabaseSchema: {
    databaseFile: string
    tables: Array<{
      name: string
      tableType: string
      columns: Array<{
        name: string
        type: string
        notNull: boolean
        defaultValue: string
        primaryKeyOrdinal: number
      }>
      keys: Array<{
        kind: 'primary' | 'unique' | 'index' | 'foreign'
        name: string
        columns: string[]
        references: string
      }>
      rowCount: number | null
    }>
  }
}

interface ReverseGeocodeAddress {
  city?: string
  town?: string
  village?: string
  county?: string
  state?: string
  country?: string
}

async function reverseGeocodeBrowserPosition(position: GeolocationPosition): Promise<string> {
  const { latitude, longitude } = position.coords
  const response = await fetch(
    `https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&lat=${latitude}&lon=${longitude}`,
  )
  const data = (await response.json()) as { address?: ReverseGeocodeAddress }
  const address = data.address ?? {}
  const place = address.city || address.town || address.village || address.county
  return [place, address.state, address.country].filter(Boolean).join(', ')
}

interface ServerConfigPayload {
  auditEnabled?: boolean
  totalJobs?: number
  totalEmployers?: number
  totalSources?: number
  searchDebugEnabled?: boolean
  debugCoverage?: ServerDebugCoverageStats
  promptVersions?: string[]
}

const HIDDEN_JOBS_CACHE_KEY = 'hiddenJobsByUrl'
const HIDDEN_COMPANIES_CACHE_KEY = 'hiddenCompaniesByName'
const READ_BONUS_AWARDED_JOBS_CACHE_KEY = 'readBonusAwardedJobsByUrl_v1'
const DISMISSED_SETUP_BANNERS_KEY = 'jobFinder_dismissedSetupBanners_v1'
const REFINE_SEARCH_HINT_DISMISSED_KEY = 'jobFinder_refineSearchHintDismissed_v1'
const CLIENT_SEARCH_TRACE_ENABLED = true
const DEFAULT_ITEMS_PER_PAGE = 100

function parseAppRouteFromHash(hashValue = typeof window === 'undefined' ? '' : window.location.hash): AppRoute {
  // Strip the query string first — a hash like "#/saved?job=<url>" has no raw "/" in its query part
  // (the job URL is percent-encoded), so splitting on "/" without dropping "?..." first left the whole
  // "saved?job=..." string as one segment, which never matched "saved" and silently fell back to Jobs.
  const pathOnly = hashValue.split('?')[0]
  const normalized = pathOnly.replace(/^#\/?/, '').split('/')[0]
  if (normalized === 'jobs' || normalized === 'saved' || normalized === 'scored' || normalized === 'hidden' || normalized === 'companies' || normalized === 'saved-employers') {
    return normalized
  }
  return 'jobs'
}

function getHashSearchParams(hashValue = typeof window === 'undefined' ? '' : window.location.hash): URLSearchParams {
  const queryIndex = hashValue.indexOf('?')
  return new URLSearchParams(queryIndex >= 0 ? hashValue.slice(queryIndex + 1) : '')
}

function getHashBase(hashValue = typeof window === 'undefined' ? '' : window.location.hash): string {
  return hashValue.split('?')[0] || '#/jobs'
}

function getJobIdFromHash(hashValue = typeof window === 'undefined' ? '' : window.location.hash): string | null {
  const jobId = getHashSearchParams(hashValue).get('job')
  return jobId && jobId.trim().length > 0 ? jobId : null
}

function getCompanyFromHash(hashValue = typeof window === 'undefined' ? '' : window.location.hash): string | null {
  const company = getHashSearchParams(hashValue).get('company')
  return company && company.trim().length > 0 ? company : null
}

function getPageFromHash(hashValue = typeof window === 'undefined' ? '' : window.location.hash): number {
  const parsed = Number(getHashSearchParams(hashValue).get('page'))
  return Number.isInteger(parsed) && parsed > 0 ? parsed : 1
}

// Each impact category has its own address (round 12, 2026-12-11): #/jobs?category=climate_energy_animal_welfare. The page and search-text hashes
// start from the current hash's params, so the category rides along with every later change.
function getCategoryFromHash(hashValue = typeof window === 'undefined' ? '' : window.location.hash): EmployerImpactCategory | null {
  const value = getHashSearchParams(hashValue).get('category')
  return EMPLOYER_IMPACT_CATEGORIES.find((category) => category === value) ?? null
}

function buildPageHash(page: number): string {
  const params = getHashSearchParams()
  const safePage = Math.max(1, Math.trunc(page))
  if (safePage === 1) params.delete('page')
  else params.set('page', String(safePage))
  const search = params.toString()
  return `${getHashBase()}${search ? `?${search}` : ''}`
}

// Seeds from the current hash's own params so an open job (job/section, set by JobTile) survives a
// search-text or location change instead of being silently dropped and closing the job drawer.
function buildSearchHash(baseHash: string, queryText: string, locationText: string): string {
  const params = getHashSearchParams(typeof window === 'undefined' ? '' : window.location.hash)
  const normalizedQuery = queryText.trim()
  const normalizedLocation = locationText.trim()
  if (normalizedQuery) params.set('q', normalizedQuery)
  else params.delete('q')
  if (normalizedLocation) params.set('loc', normalizedLocation)
  else params.delete('loc')
  params.delete('page')
  const search = params.toString()
  return `${baseHash || '#/jobs'}${search ? `?${search}` : ''}`
}

function traceClientSearch(message: string, extra?: Record<string, unknown>): void {
  if (!CLIENT_SEARCH_TRACE_ENABLED) {
    return
  }
  if (extra) {
    console.log(`[client][searchTrace] ${message}`, extra)
    return
  }
  console.log(`[client][searchTrace] ${message}`)
}

function normalizeCompanyName(companyName?: string): string {
  return String(companyName ?? '').trim().toLowerCase()
}

function getLocalDateKey(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function hasNoteContent(note?: UserJobNote): boolean {
  if (!note) {
    return false
  }
  return note.userScore !== null || String(note.notes ?? '').trim().length > 0
}

function readStringArrayCache(cacheKey: string): string[] {
  if (typeof window === 'undefined') {
    return []
  }

  try {
    const raw = window.localStorage.getItem(cacheKey)
    if (!raw) {
      return []
    }
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) {
      return []
    }
    return parsed
      .map((entry) => String(entry ?? '').trim())
      .filter((entry) => entry.length > 0)
  } catch {
    return []
  }
}

function writeStringArrayCache(cacheKey: string, entries: string[]): void {
  if (typeof window === 'undefined') {
    return
  }

  window.localStorage.setItem(cacheKey, JSON.stringify(entries))
}

function readDismissedSetupBanners(): { resume: boolean; location: boolean } {
  if (typeof window === 'undefined') {
    return { resume: false, location: false }
  }

  try {
    const parsed = JSON.parse(window.localStorage.getItem(DISMISSED_SETUP_BANNERS_KEY) ?? '{}') as Partial<{ resume: boolean; location: boolean }>
    return { resume: Boolean(parsed.resume), location: Boolean(parsed.location) }
  } catch {
    return { resume: false, location: false }
  }
}

function readRefineSearchHintDismissed(): boolean {
  if (typeof window === 'undefined') {
    return false
  }
  return window.localStorage.getItem(REFINE_SEARCH_HINT_DISMISSED_KEY) === 'true'
}

const savedSettings = loadClientSearchSettings()

const hasSavedSearchParameters = Boolean(
  savedSettings.query.trim()
  || savedSettings.locationText.trim()
  || savedSettings.resumeText.trim()
  || savedSettings.uploadedResumeName.trim()
  || savedSettings.userRatingMode !== 'none'
  || !savedSettings.includeRemoteJobs
  || savedSettings.includeInPersonJobs === false
  || savedSettings.includeHybridJobs === false
  || (savedSettings.middlemen ?? 'include') !== 'include'
  || savedSettings.hideApplied
  || savedSettings.hideTagColors.length > 0
  || Object.values(savedSettings.scoreWeights).some((weight) => weight !== 1)
)

/** How long a change of search settings waits for another before the search goes out (the owner, 2026-10-17). */
const SEARCH_SETTLE_MS = 1500

function formatDebugTextLines(entries: Array<{ label: string; count: number; pct: number }>, pctSuffix = '%'): string[] {
  return entries.map((entry) => `- ${entry.label}: ${entry.count.toLocaleString()} (${entry.pct.toFixed(1)}${pctSuffix})`)
}

interface SourceStatsRow {
  label: string
  totalCount: number | null
  totalPct: number | null
  missingDescCount: number | null
  missingDescPct: number | null
  cacheLoadCount: number | null
  cacheLoadPct: number | null
  freshLoadCount: number | null
  freshLoadPct: number | null
  urlHitCount: number | null
  urlHitPct: number | null
  urlMissCount: number | null
  urlMissPct: number | null
  traversalPlanned: number | null
  traversalActual: number | null
  traversalPct: number | null
  traversalStopReason: string
}

type SourceStatsSortKey = Exclude<keyof SourceStatsRow, 'label' | 'traversalStopReason'>

function buildSourceStatsRows(coverage: ServerDebugCoverageStats | null): SourceStatsRow[] {
  if (!coverage) {
    return []
  }
  const rows = new Map<string, SourceStatsRow>()
  const getRow = (label: string): SourceStatsRow => {
    let row = rows.get(label)
    if (!row) {
      row = {
        label,
        totalCount: null,
        totalPct: null,
        missingDescCount: null,
        missingDescPct: null,
        cacheLoadCount: null,
        cacheLoadPct: null,
        freshLoadCount: null,
        freshLoadPct: null,
        urlHitCount: null,
        urlHitPct: null,
        urlMissCount: null,
        urlMissPct: null,
        traversalPlanned: null,
        traversalActual: null,
        traversalPct: null,
        traversalStopReason: '',
      }
      rows.set(label, row)
    }
    return row
  }

  for (const entry of coverage.sourceBreakdown ?? []) {
    const row = getRow(entry.label)
    row.totalCount = entry.count
    row.totalPct = entry.pct
  }
  for (const entry of coverage.missingDescriptionSources ?? []) {
    const row = getRow(entry.label)
    row.missingDescCount = entry.count
    row.missingDescPct = entry.pct
  }
  for (const entry of coverage.scrapeLoad?.cacheSources ?? []) {
    const row = getRow(entry.label)
    row.cacheLoadCount = entry.count
    row.cacheLoadPct = entry.pct
  }
  for (const entry of coverage.scrapeLoad?.sourceSources ?? []) {
    const row = getRow(entry.label)
    row.freshLoadCount = entry.count
    row.freshLoadPct = entry.pct
  }
  for (const entry of coverage.scrapeLoad?.urlCache?.hitSources ?? []) {
    const row = getRow(entry.label)
    row.urlHitCount = entry.count
    row.urlHitPct = entry.pct
  }
  for (const entry of coverage.scrapeLoad?.urlCache?.missSources ?? []) {
    const row = getRow(entry.label)
    row.urlMissCount = entry.count
    row.urlMissPct = entry.pct
  }
  for (const entry of coverage.scrapeLoad?.scraperUrlTraversal ?? []) {
    const row = getRow(entry.label)
    row.traversalPlanned = entry.plannedUrlCount
    row.traversalActual = entry.actualUrlCount
    row.traversalPct = entry.actualVsPlannedPct
    row.traversalStopReason = entry.stopReason
  }

  return Array.from(rows.values())
}

function formatSchemaColumn(column: {
  name: string
  type: string
  notNull: boolean
  defaultValue: string
  primaryKeyOrdinal: number
}): string {
  const parts: string[] = [column.name]
  if (column.type) {
    parts.push(column.type)
  }
  if (column.primaryKeyOrdinal > 0) {
    parts.push(`pk${column.primaryKeyOrdinal}`)
  }
  if (column.notNull) {
    parts.push('not null')
  }
  if (column.defaultValue) {
    parts.push(`default ${column.defaultValue}`)
  }
  return parts.join(' ')
}

function formatSchemaKey(key: {
  kind: 'primary' | 'unique' | 'index' | 'foreign'
  name: string
  columns: string[]
  references: string
}): string {
  const columnsText = key.columns.length > 0 ? key.columns.join(', ') : 'n/a'
  const referencesText = key.references ? ` -> ${key.references}` : ''
  return `${key.kind} ${key.name} (${columnsText})${referencesText}`
}

function App() {
  const [activeRoute, setActiveRoute] = useState<AppRoute>(() => parseAppRouteFromHash())
  const [activeJobRouteId, setActiveJobRouteId] = useState<string | null>(() => getJobIdFromHash())
  // A job opened via direct link (#/...?job=<url>) that isn't in the current results — fetched on its own via job:get.
  const [directLinkJobWrapper, setDirectLinkJobWrapper] = useState<any | null>(null)
  const [activeCompanyName, setActiveCompanyName] = useState<string | null>(() => getCompanyFromHash())
  const [resumeText, setResumeText] = useState(savedSettings.resumeText)
  // The owner, 2026-12-13: an on/off switch in the résumé popover that pauses résumé matching without deleting the résumé. Off sends no résumé text.
  const [isResumeMatchingEnabled, setIsResumeMatchingEnabled] = useState(savedSettings.resumeMatchingEnabled !== false)
  const matchedResumeText = isResumeMatchingEnabled ? resumeText : ''
  const [uploadedResumeName, setUploadedResumeName] = useState(savedSettings.uploadedResumeName)
  const [locationText, setLocationText] = useState(savedSettings.locationText)
  const [query, setQuery] = useState(savedSettings.query)
  const [routeSearchQueries, setRouteSearchQueries] = useState<Record<AppRoute, string>>({ ...EMPTY_ROUTE_QUERIES, jobs: savedSettings.query })
  const [employerDetailSearchQuery, setEmployerDetailSearchQuery] = useState('')
  const [jobs, setJobs] = useState<any[]>([])
  const [employers, setEmployers] = useState<RankedEmployerWrapper[]>([])
  const [activeEmployer, setActiveEmployer] = useState<RankedEmployerWrapper | null>(null)
  const [companyJobs, setCompanyJobs] = useState<any[]>([])
  // One page of an employer's jobs comes from the server (Target has 15k+: all at once locked the page up).
  const [companyJobsTotal, setCompanyJobsTotal] = useState(0)
  // Phones: the sidebar (filters, navigation) is a drawer from the left.
  const [isSidebarOpen, setIsSidebarOpen] = useState(false)
  const [companyJobsTotalBeforeQuery, setCompanyJobsTotalBeforeQuery] = useState(0)
  const [isEmployerSearching, setIsEmployerSearching] = useState(false)
  const [employerTotalItems, setEmployerTotalItems] = useState(0)
  const [totalItems, setTotalItems] = useState(0)
  const [, setSearchMeta] = useState<JobDistributionMeta | null>(null)
  const [isSearching, setIsSearching] = useState(true)
  const [openAiCorpusSignal, setOpenAiCorpusSignal] = useState(0)
  const [searchStart, setSearchStart] = useState(() => (getPageFromHash() - 1) * DEFAULT_ITEMS_PER_PAGE)
  const [searchEnd, setSearchEnd] = useState(() => getPageFromHash() * DEFAULT_ITEMS_PER_PAGE)
  const [scoreWeights, setScoreWeights] = useState<ScoreWeights>(() => snapScoreWeights(savedSettings.scoreWeights))
  const [salaryBand, setSalaryBand] = useState<SalaryBand | null>(() => loadSalaryBand())
  useEffect(() => { saveSalaryBand(salaryBand) }, [salaryBand])
  const [salaryModel, setSalaryModel] = useState<SalaryModel>(() => loadSalaryModel())
  useEffect(() => { saveSalaryModel(salaryModel) }, [salaryModel])
  const [prioritizedEmployerImpactCategory, setPrioritizedEmployerImpactCategory] = useState<EmployerImpactCategory | null>(() => getCategoryFromHash() ?? loadPrioritizedEmployerImpactCategory())
  const [auditResults, setAuditResults] = useState<Record<string, { auditScore: number; auditText: string; error?: string }>>({})
  const [auditEnabled, setAuditEnabled] = useState(false)
  const [totalJobsInDb, setTotalJobsInDb] = useState(0)
  const [totalEmployersInDb, setTotalEmployersInDb] = useState(0)
  const [totalSourcesInDb, setTotalSourcesInDb] = useState(0)
  const [searchDebugEnabled, setSearchDebugEnabled] = useState(false)
  const [promptVersions, setPromptVersions] = useState<string[]>([])
  const [selectedPromptVersion, setSelectedPromptVersion] = useState('')
  const [globalDebugCoverage, setGlobalDebugCoverage] = useState<ServerDebugCoverageStats | null>(null)
  const [impactResults, setImpactResults] = useState<Record<string, { ai_impact_score: number; ai_impact_summary: string; error?: string }>>({})
  const [qualityOfLifeResults, setQualityOfLifeResults] = useState<Record<string, { employeeQualityOfLifeScore: number; employeeQualityOfLifeSummary: string; error?: string }>>({})
  const [hiddenJobUrls, setHiddenJobUrls] = useState<string[]>(() => readStringArrayCache(HIDDEN_JOBS_CACHE_KEY))
  const [hiddenCompanies, setHiddenCompanies] = useState<string[]>(() => readStringArrayCache(HIDDEN_COMPANIES_CACHE_KEY))
  const [showHiddenJobs, setShowHiddenJobs] = useState(false)
  const [showClosedJobs, setShowClosedJobs] = useState(false)
  const [savedJobIds, setSavedJobIds] = useState<string[]>(() => loadSavedJobIdsWithScoredJobs())
  const [savedEmployers, setSavedEmployers] = useState<RankedEmployerWrapper[]>(() => loadSavedEmployers<RankedEmployerWrapper>())
  const [interactedJobWrappers, setInteractedJobWrappers] = useState<Record<string, any>>(() => loadInteractedJobWrappers())
  const [readBonusAwardedJobUrls, setReadBonusAwardedJobUrls] = useState<string[]>(() => readStringArrayCache(READ_BONUS_AWARDED_JOBS_CACHE_KEY))
  const [userNotesByJob, setUserNotesByJob] = useState<Record<string, UserJobNote>>(() => loadAllUserNotes().perJob)
  const [userNotesByCompany, setUserNotesByCompany] = useState<Record<string, UserJobNote>>(() => loadAllUserNotes().perCompany)
  const [companyColorTagsByCompany, setCompanyColorTagsByCompany] = useState<Record<string, CompanyTagColor[]>>(() => loadCompanyColorTagsByCompany())
  const [jobStatusesByCompany, setJobStatusesByCompany] = useState<JobStatusesByCompany>(() => loadJobStatusesByCompany())
  const [addedJobs, setAddedJobs] = useState<AddedLocalJob[]>(() => loadAddedJobs())
  const [dailyNoteAddsByDay, setDailyNoteAddsByDay] = useState<Record<string, number>>(() => loadUserNotesDailyActivity())
  const [jobsViewedByDay, setJobsViewedByDay] = useState<Record<string, number>>(() => loadJobsViewedDailyActivity())
  const [commentsWrittenByDay, setCommentsWrittenByDay] = useState<Record<string, number>>(() => loadCommentsWrittenDailyActivity())
  const [userCreatedJobsByDay, setUserCreatedJobsByDay] = useState<Record<string, number>>(() => loadUserCreatedJobsDailyActivity())
  const [dailyScoreBreakdownByDay, setDailyScoreBreakdownByDay] = useState<DailyScoreBreakdownByDay>(() => loadDailyScoreBreakdownByDay())
  const [userRatingMode, setUserRatingMode] = useState<UserRatingMode>(savedSettings.userRatingMode)
  const [includeRemoteJobs, setIncludeRemoteJobs] = useState(savedSettings.includeRemoteJobs)
  const [includeInPersonJobs, setIncludeInPersonJobs] = useState(savedSettings.includeInPersonJobs ?? true)
  const [includeHybridJobs, setIncludeHybridJobs] = useState(savedSettings.includeHybridJobs ?? true)
  const [seniority, setSeniority] = useState<string | null>(savedSettings.seniority ?? null)
  const [middlemanFilter, setMiddlemanFilter] = useState<MiddlemanFilter>(savedSettings.middlemen ?? 'include')
  const [hideApplied, setHideApplied] = useState(savedSettings.hideApplied)
  const [hideTagColors, setHideTagColors] = useState<import('./ClientSaveLoad').CompanyTagColor[]>(savedSettings.hideTagColors)
  const [searchDebugInfo, setSearchDebugInfo] = useState<{
    cacheHit?: boolean
    userLat: number | null
    userLon: number | null
    locationText: string
    query: string
    totalJobsInput: number
    totalJobsVisible: number
    totalJobsMatched: number
    timings?: {
      filterMs: number
      queryMatchMs: number
      userGeocodeMs: number
      jobGeocodeMs: number
      jobGeoHadCoords: number
      jobGeoNewlyGeocoded: number
      jobGeoSkipped: number
      scoreTotalMs: number
      scoreResumeMs: number
      scoreLocationMs: number
      scoreFreshnessMs: number
      scoreAuditMs: number
      scoreQolMs: number
      scoreImpactMs: number
      scoreSortMs: number
      userRatingSortMs: number
      totalMs: number
    }
    exclusions?: {
      hiddenByUrl: number
      hiddenByCompany: number
      remoteJobsFiltered: number
      userRatingFiltered: number
      promptVersionFiltered?: number
      userRatingFilterMode: string
      queryMismatch: number
    }
  } | null>(null)
  const [, setClockTick] = useState(0)
  const [tagCloud, setTagCloud] = useState<TagCloudEntry[]>([])
  const [isResumeLoading, setIsResumeLoading] = useState(false)
  const [isSocketConnected, setIsSocketConnected] = useState(socket.connected)
  const [isTrackerOpen, setIsTrackerOpen] = useState(false)
  const sitePage = useSitePage()
  const scoreMatrix = useScoreMatrix()
  const [recalculateNonce, setRecalculateNonce] = useState(0)
  const [isLocationPopoverOpen, setIsLocationPopoverOpen] = useState(false)
  const [isResumePopoverOpen, setIsResumePopoverOpen] = useState(false)
  const [isRefineSearchHintDismissed, setIsRefineSearchHintDismissed] = useState(readRefineSearchHintDismissed)
  const [dismissedSetupBanners, setDismissedSetupBanners] = useState(readDismissedSetupBanners)
  const [isDebugTextPopoverOpen, setIsDebugTextPopoverOpen] = useState(false)
  const [debugTextCopyStatus, setDebugTextCopyStatus] = useState('')
  const [sourceStatsSortKey, setSourceStatsSortKey] = useState<SourceStatsSortKey>('totalCount')
  const [sourceStatsSortDir, setSourceStatsSortDir] = useState<'asc' | 'desc'>('desc')
  const [isActionsMenuOpen, setIsActionsMenuOpen] = useState(false)
  const hasSentInitialSearchRef = useRef(false)
  const initialPayloadRequestedRef = useRef(false)
  const skipNextAutoSearchRef = useRef(false)
  const initialSearchResponsePendingRef = useRef(false)
  const initialSearchTimerRef = useRef<number | null>(null)
  const lastAutoSearchSignatureRef = useRef<string | null>(null)
  // The search's words, page and route as last searched: a change to them searches at once, any other waits (SEARCH_SETTLE_MS).
  const lastPrimarySearchRef = useRef<string | null>(null)
  const lastPrimaryEmployerSearchRef = useRef<string | null>(null)
  const lastRecalculateNonceRef = useRef(0)
  const lastSearchParametersSignatureRef = useRef<string | null>(null)
  const previousRouteRef = useRef<AppRoute>(parseAppRouteFromHash())
  const previousCompanyRef = useRef<string | null>(getCompanyFromHash())
  const hasSearchResultsRef = useRef(false)
  const debugTextAreaRef = useRef<HTMLTextAreaElement | null>(null)
  const actionsPanelRef = useRef<HTMLDivElement | null>(null)
  const topbarActionsMenuRef = useRef<HTMLDivElement | null>(null)
  const selectedResumeIds: string[] = []
  const resumeCatalogById = {}

  useEffect(() => {
    const handleRouteChange = () => {
      const nextRoute = parseAppRouteFromHash()
      setIsSidebarOpen(false)
      const routeChanged = previousRouteRef.current !== nextRoute
      previousRouteRef.current = nextRoute
      setActiveRoute(nextRoute)
      const nextPage = routeChanged ? 1 : getPageFromHash()
      setSearchStart((nextPage - 1) * DEFAULT_ITEMS_PER_PAGE)
      setSearchEnd(nextPage * DEFAULT_ITEMS_PER_PAGE)
      setActiveJobRouteId(getJobIdFromHash())
      const nextCompanyName = getCompanyFromHash()
      // A search within an employer's jobs stays while paging through them; another employer starts afresh.
      const companyChanged = previousCompanyRef.current !== nextCompanyName
      previousCompanyRef.current = nextCompanyName
      setActiveCompanyName(nextCompanyName)
      const params = getHashSearchParams()
      const queryParam = params.get('q')
      const locationParam = params.get('loc')
      if (nextRoute === 'companies' && nextCompanyName) {
        if (companyChanged) setEmployerDetailSearchQuery('')
      } else if (queryParam !== null) {
        if (nextRoute === 'jobs') {
          setQuery(queryParam)
        }
        setRouteSearchQueries((prev) => ({ ...prev, [nextRoute]: queryParam }))
      } else if (window.location.hash.includes('?')) {
        if (nextRoute === 'jobs') {
          setQuery('')
        }
        setRouteSearchQueries((prev) => ({ ...prev, [nextRoute]: '' }))
      }
      if (locationParam !== null) {
        setLocationText(locationParam)
      }
    }
    window.addEventListener('hashchange', handleRouteChange)
    handleRouteChange()
    return () => window.removeEventListener('hashchange', handleRouteChange)
  }, [])

  useEffect(() => {
    if (activeRoute === 'companies' && activeCompanyName) {
      window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
    }
  }, [activeRoute, activeCompanyName])

  useEffect(() => {
    if (!isActionsMenuOpen) {
      return
    }

    const handlePointerDown = (event: MouseEvent) => {
      if (!topbarActionsMenuRef.current?.contains(event.target as Node)) {
        setIsActionsMenuOpen(false)
      }
    }

    document.addEventListener('mousedown', handlePointerDown)
    return () => document.removeEventListener('mousedown', handlePointerDown)
  }, [isActionsMenuOpen])

  const itemsPerPage = Math.max(1, searchEnd - searchStart)
  const currentPage = Math.floor(searchStart / itemsPerPage) + 1

  const handlePageChange = (page: number) => {
    const safePage = Math.max(1, page)
    const nextStart = (safePage - 1) * itemsPerPage
    setSearchStart(nextStart)
    setSearchEnd(nextStart + itemsPerPage)
    window.location.hash = buildPageHash(safePage)
  }

  // The mobile bar's links, as the sidebar builds its own (the location carries over).
  const mobileRouteHref = (route: string): string => (
    `#/${route}${locationText.trim() ? `?${new URLSearchParams({ loc: locationText.trim() }).toString()}` : ''}`
  )

  const handleTextSearch = (nextQuery: string) => {
    if (activeRoute === 'jobs') {
      setQuery(nextQuery)
    }
    if (activeRoute === 'companies' && activeCompanyName) {
      setEmployerDetailSearchQuery(nextQuery)
      // A new search starts on its first page.
      if (currentPage !== 1) {
        window.location.hash = buildPageHash(1)
      }
      return
    }
    setRouteSearchQueries((prev) => ({ ...prev, [activeRoute]: nextQuery }))
    window.location.hash = buildSearchHash(getHashBase(), nextQuery, locationText)
  }

  const handleOpenEmployer = (companyName: string) => {
    setActiveEmployer(employers.find((wrapper) => wrapper.employer.name === companyName) ?? null)
    setEmployerDetailSearchQuery('')
    const params = getHashSearchParams()
    params.set('company', companyName)
    params.delete('job')
    params.delete('q')
    params.delete('page')
    window.location.hash = `#/companies?${params.toString()}`
  }

  const handleToggleSavedEmployer = (wrapper: RankedEmployerWrapper) => {
    setSavedEmployers((previous) => {
      const next = previous.some((saved) => saved.employer.name === wrapper.employer.name)
        ? previous.filter((saved) => saved.employer.name !== wrapper.employer.name)
        : [...previous, wrapper]
      saveSavedEmployers(next)
      return next
    })
  }

  // Back from an employer's page goes back one level (the owner, 2026-10-15): to the page it was opened from (a job
  // posting, a search, the employer list), else to the employer list.
  const employerReturnHash = useRef<string | null>(null)
  useEffect(() => {
    let lastHash = window.location.hash
    const companyOf = (hash: string) => new URLSearchParams(hash.split('?')[1] ?? '').get('company')
    const onHashChange = () => {
      const next = window.location.hash
      const company = companyOf(next)
      if (company && companyOf(lastHash) !== company) employerReturnHash.current = lastHash || '#/jobs'
      if (!company) employerReturnHash.current = null
      lastHash = next
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])
  const handleEmployerBack = () => {
    const back = employerReturnHash.current
    if (back !== null) {
      employerReturnHash.current = null
      setActiveEmployer(null)
      window.location.hash = back
      return
    }
    handleCloseEmployer()
  }

  const handleCloseEmployer = () => {
    setActiveEmployer(null)
    const params = getHashSearchParams()
    params.delete('company')
    params.delete('job')
    const employerSearchQuery = routeSearchQueries.companies.trim()
    if (employerSearchQuery) {
      params.set('q', employerSearchQuery)
    } else {
      params.delete('q')
    }
    const search = params.toString()
    window.location.hash = `#/companies${search ? `?${search}` : ''}`
  }

  const handleLocationSelect = (nextLocationText: string) => {
    setLocationText(nextLocationText)
    window.location.hash = buildSearchHash(getHashBase(), routeSearchQueries[activeRoute] ?? '', nextLocationText)
  }

  const handleIncludeRemoteJobsChange = (value: boolean) => {
    setIncludeRemoteJobs(value)
    if (!value && !includeInPersonJobs && !includeHybridJobs) {
      setIncludeInPersonJobs(true)
    }
  }

  const handleIncludeInPersonJobsChange = (value: boolean) => {
    if (!value && !includeRemoteJobs && !includeHybridJobs) {
      setIncludeInPersonJobs(true)
      return
    }
    setIncludeInPersonJobs(value)
  }

  const handleIncludeHybridJobsChange = (value: boolean) => {
    if (!value && !includeRemoteJobs && !includeInPersonJobs) {
      setIncludeInPersonJobs(true)
      return
    }
    setIncludeHybridJobs(value)
  }

  useEffect(() => {
    const hasSavedLocation = savedSettings.locationText.trim().length > 0
    const hasUrlLocation = getHashSearchParams().has('loc')
    if (hasSavedLocation || hasUrlLocation || !('geolocation' in navigator)) {
      return
    }

    let cancelled = false

    navigator.geolocation.getCurrentPosition(
      async (position) => {
        try {
          const detectedLocation = await reverseGeocodeBrowserPosition(position)
          if (!cancelled && detectedLocation.trim().length > 0) {
            setLocationText((current) => {
              if (current.trim().length > 0) {
                return current
              }
              window.location.hash = buildSearchHash(getHashBase(), routeSearchQueries[activeRoute] ?? '', detectedLocation)
              return detectedLocation
            })
          }
        } catch (error) {
          console.warn('Failed to detect startup location:', error)
        }
      },
      () => {},
      { timeout: 10000 },
    )

    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    const onSearchResults = (response: { results: any[]; total: number; meta?: JobDistributionMeta; error?: string; isInitialResponse?: boolean; aiPayloads?: Record<string, unknown> }) => {
      // Each employer's AI payload comes once per page (socketPage.ts forClient): back on each of its jobs.
      if (response?.aiPayloads && Array.isArray(response.results)) {
        const payloads = response.aiPayloads
        response.results = response.results.map((wrapper) => (wrapper?.aiPayloadRef && !wrapper.aiPayload
          ? { ...wrapper, aiPayload: payloads[wrapper.aiPayloadRef] } : wrapper))
      }
      traceClientSearch('search:results received', {
        isInitialResponse: Boolean(response?.isInitialResponse),
        hasError: Boolean(response?.error),
        resultCount: Array.isArray(response?.results) ? response.results.length : -1,
        total: response?.total,
      })

      if (response?.isInitialResponse && !initialPayloadRequestedRef.current) {
        traceClientSearch('ignoring unsolicited initial response')
        return
      }

      if (response?.isInitialResponse && initialSearchResponsePendingRef.current) {
        traceClientSearch('ignoring initial response while client initial search is pending')
        return
      }

      if (response?.isInitialResponse && hasSearchResultsRef.current) {
        traceClientSearch('ignoring initial response because non-initial results already exist')
        return
      }

      if (!response?.isInitialResponse) {
        initialSearchResponsePendingRef.current = false
      }

      // Ignore empty result sets — they can arrive out-of-order and would wipe
      // a valid results list that is already displayed.
      if (!response?.results || response.results.length === 0) {
        traceClientSearch('ignoring empty search result payload')
        setIsSearching(false)
        return
      }

      setIsSearching(false)
      if (response?.results) {
        console.log('Received search results:', response.results)
        hasSearchResultsRef.current = response.results.length > 0
        setJobs(response.results)
        setTotalItems(typeof response.total === 'number' ? response.total : response.results.length)
        setSearchMeta(response.meta ?? null)
        setSearchDebugInfo(response.meta?.debugInfo ?? null)
        // Migrate any legacy per-URL statuses to per-company using this result set
        const legacyByUrl = loadJobStatusesByUrl()
        if (Object.keys(legacyByUrl).length > 0) {
          const urlToCompany: Record<string, string> = {}
          for (const wrapper of response.results) {
            const url = String(wrapper?.job?.source_url ?? '').trim()
            const company = String(wrapper?.job?.company_name ?? '').trim()
            if (url && company) urlToCompany[url] = company
          }
          setJobStatusesByCompany((prev) => migrateJobStatusesToCompany(legacyByUrl, prev, urlToCompany))
        }
      }
    }

    const onConnect = () => {
      setIsSocketConnected(true)
      if (!hasSavedSearchParameters && !initialPayloadRequestedRef.current) {
        initialPayloadRequestedRef.current = true
        hasSentInitialSearchRef.current = true
        skipNextAutoSearchRef.current = true
        socket.emit('search:initial')
        traceClientSearch('requested server initial search results')
      }
      traceClientSearch('socket connected', {
        socketId: socket.id,
        connected: socket.connected,
      })
    }

    const onDisconnect = (reason: string) => {
      setIsSocketConnected(false)
      traceClientSearch('socket disconnected', {
        reason,
        connected: socket.connected,
      })
    }

    const onConnectError = (error: Error) => {
      traceClientSearch('socket connect_error', {
        message: error?.message,
        name: error?.name,
      })
    }

    const onAuditResult = (payload: { source_url?: string; auditScore: number; auditText: string; error?: string }) => {
      if (payload?.source_url) {
        setAuditResults((prev) => ({ ...prev, [payload.source_url!]: payload }))
      }
    }

    const onImpactResult = (payload: { source_url?: string; ai_impact_score?: number; ai_impact_summary?: string; impactScore?: number; impactSummary?: string; error?: string }) => {
      if (payload?.source_url) {
        setImpactResults((prev) => ({
          ...prev,
          [payload.source_url!]: {
            ai_impact_score: Number(payload.ai_impact_score ?? payload.impactScore ?? 0),
            ai_impact_summary: String(payload.ai_impact_summary ?? payload.impactSummary ?? ''),
            error: payload.error,
          },
        }))
      }
    }

    const onQualityOfLifeResult = (payload: {
      source_url?: string
      employeeQualityOfLifeScore?: number
      employeeQualityOfLifeSummary?: string
      error?: string
    }) => {
      if (payload?.source_url) {
        setQualityOfLifeResults((prev) => ({
          ...prev,
          [payload.source_url!]: {
            employeeQualityOfLifeScore: Number(payload.employeeQualityOfLifeScore ?? 0),
            employeeQualityOfLifeSummary: String(payload.employeeQualityOfLifeSummary ?? ''),
            error: payload.error,
          },
        }))
      }
    }

    socket.on('search:results', onSearchResults)
    socket.on('job:audit:result', onAuditResult)
    socket.on('job:impact:result', onImpactResult)
    socket.on('job:qualityOfLife:result', onQualityOfLifeResult)
    socket.on('server:tagCloud', (entries: TagCloudEntry[]) => {
      if (Array.isArray(entries) && entries.length > 0) {
        setTagCloud(entries)
      }
    })
    socket.on('server:scoreDistribution', (meta: JobDistributionMeta) => {
      if (meta && typeof meta === 'object') {
        setSearchMeta((current) => current ?? meta)
      }
    })
    socket.on('server:config', (config: ServerConfigPayload) => {
      traceClientSearch('server:config received', {
        auditEnabled: config?.auditEnabled,
        totalJobs: config?.totalJobs,
        searchDebugEnabled: config?.searchDebugEnabled,
        promptVersions: Array.isArray(config?.promptVersions) ? config.promptVersions.length : 0,
      })
      if (typeof config?.auditEnabled === 'boolean') {
        setAuditEnabled(config.auditEnabled)
      }
      if (typeof config?.totalJobs === 'number' && config.totalJobs > 0) {
        setTotalJobsInDb(config.totalJobs)
      }
      if (typeof config?.totalEmployers === 'number') {
        setTotalEmployersInDb(config.totalEmployers)
      }
      if (typeof config?.totalSources === 'number') {
        setTotalSourcesInDb(config.totalSources)
      }
      const debugEnabled = config?.searchDebugEnabled === true
      setSearchDebugEnabled(debugEnabled)
      setGlobalDebugCoverage(debugEnabled && config?.debugCoverage ? config.debugCoverage : null)
      const nextPromptVersions = debugEnabled && Array.isArray(config?.promptVersions)
        ? config.promptVersions
            .map((value) => String(value ?? '').trim())
            .filter((value) => value.length > 0)
        : []
      setPromptVersions(nextPromptVersions)
      setSelectedPromptVersion((current) => (nextPromptVersions.includes(current) ? current : ''))
    })
    socket.on('server:debugCoverage', (debugCoverage: ServerDebugCoverageStats) => {
      if (debugCoverage && typeof debugCoverage === 'object') {
        setGlobalDebugCoverage(debugCoverage)
      }
    })
    socket.on('connect', onConnect)
    socket.on('disconnect', onDisconnect)
    socket.on('connect_error', onConnectError)

    if (socket.connected) {
      onConnect()
    }

    traceClientSearch('search listeners attached', {
      connected: socket.connected,
      socketId: socket.id,
    })

    return () => {
      socket.off('search:results', onSearchResults)
      socket.off('job:audit:result', onAuditResult)
      socket.off('job:impact:result', onImpactResult)
      socket.off('job:qualityOfLife:result', onQualityOfLifeResult)
      socket.off('server:tagCloud')
      socket.off('server:scoreDistribution')
      socket.off('server:config')
      socket.off('server:debugCoverage')
      socket.off('connect', onConnect)
      socket.off('disconnect', onDisconnect)
      socket.off('connect_error', onConnectError)
      traceClientSearch('search listeners detached')
    }
  }, [])

  useEffect(() => {
    writeStringArrayCache(HIDDEN_JOBS_CACHE_KEY, hiddenJobUrls)
  }, [hiddenJobUrls])

  useEffect(() => {
    writeStringArrayCache(HIDDEN_COMPANIES_CACHE_KEY, hiddenCompanies)
  }, [hiddenCompanies])

  useEffect(() => {
    saveSavedJobIds(savedJobIds)
  }, [savedJobIds])

  useEffect(() => {
    saveSavedEmployers(savedEmployers)
  }, [savedEmployers])

  useEffect(() => {
    saveInteractedJobWrappers(interactedJobWrappers)
  }, [interactedJobWrappers])

  useEffect(() => {
    writeStringArrayCache(READ_BONUS_AWARDED_JOBS_CACHE_KEY, readBonusAwardedJobUrls)
  }, [readBonusAwardedJobUrls])

  useEffect(() => {
    if (!searchDebugEnabled && selectedPromptVersion) {
      setSelectedPromptVersion('')
    }
  }, [searchDebugEnabled, selectedPromptVersion])

  useEffect(() => {
    saveClientSearchSettings({
      query,
      locationText,
      resumeText,
      uploadedResumeName,
      resumeMatchingEnabled: isResumeMatchingEnabled,
      userRatingMode,
      includeRemoteJobs,
      includeInPersonJobs,
      includeHybridJobs,
      seniority,
      middlemen: middlemanFilter,
      hideApplied,
      hideTagColors,
      scoreWeights,
    })
  }, [query, locationText, resumeText, uploadedResumeName, isResumeMatchingEnabled, userRatingMode, includeRemoteJobs, includeInPersonJobs, includeHybridJobs, seniority, middlemanFilter, hideApplied, hideTagColors, scoreWeights])

  useEffect(() => {
    savePrioritizedEmployerImpactCategory(prioritizedEmployerImpactCategory)
  }, [prioritizedEmployerImpactCategory])

  // The picked category is in the address (replaceState: no history entry and no hashchange), and an address that names one (a pasted link,
  // back and forward) picks it.
  useEffect(() => {
    const params = getHashSearchParams()
    if (prioritizedEmployerImpactCategory) params.set('category', prioritizedEmployerImpactCategory)
    else params.delete('category')
    const search = params.toString()
    const next = `${getHashBase()}${search ? `?${search}` : ''}`
    if (next !== window.location.hash) window.history.replaceState(null, '', next)
  }, [prioritizedEmployerImpactCategory])
  useEffect(() => {
    const follow = () => {
      const fromAddress = getCategoryFromHash()
      if (fromAddress) setPrioritizedEmployerImpactCategory(fromAddress)
    }
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])

  // The site takes the colour of the picked category (CategoryTheme.css reads this attribute on <html>, so dialogs outside the app shell follow too).
  useEffect(() => {
    const tone = prioritizedEmployerImpactCategory ? EMPLOYER_IMPACT_CATEGORY_SYMBOLS[prioritizedEmployerImpactCategory].tone : null
    if (tone && prioritizedEmployerImpactCategory) {
      document.documentElement.dataset.categoryTone = tone
      document.documentElement.dataset.category = prioritizedEmployerImpactCategory
    } else {
      delete document.documentElement.dataset.categoryTone
      delete document.documentElement.dataset.category
    }
    return () => { delete document.documentElement.dataset.categoryTone; delete document.documentElement.dataset.category }
  }, [prioritizedEmployerImpactCategory])

  const userRatingsPayload = useMemo(() => {
    const jobRatingsByUrl = Object.fromEntries(
      Object.entries(userNotesByJob)
        .map(([sourceUrl, note]) => {
          const normalizedSourceUrl = String(sourceUrl ?? '').trim()
          const score = Number(note?.userScore)
          return [normalizedSourceUrl, Number.isFinite(score) ? score : NaN] as const
        })
        .filter(([sourceUrl, score]) => sourceUrl.length > 0 && Number.isFinite(score)),
    )

    const companyRatingsByName = Object.fromEntries(
      Object.entries(userNotesByCompany)
        .map(([companyName, note]) => {
          const normalizedCompanyName = normalizeCompanyName(companyName)
          const score = Number(note?.userScore)
          return [normalizedCompanyName, Number.isFinite(score) ? score : NaN] as const
        })
        .filter(([companyName, score]) => companyName.length > 0 && Number.isFinite(score)),
    )

    return {
      jobRatingsByUrl,
      companyRatingsByName,
    }
  }, [userNotesByCompany, userNotesByJob])

  const ratedJobUrls = useMemo(
    () => Object.keys(userRatingsPayload.jobRatingsByUrl),
    [userRatingsPayload],
  )

  const ratedCompanies = useMemo(
    () => Object.keys(userRatingsPayload.companyRatingsByName),
    [userRatingsPayload],
  )

  const userRatingFilter = useMemo(() => {
    if (userRatingMode !== 'ratedOnly') {
      return null
    }

    return {
      ratedJobUrls,
      ratedCompanies,
    }
  }, [userRatingMode, ratedJobUrls, ratedCompanies])

  const addedJobsSearchPayload = useMemo(
    () =>
      addedJobs.map((job) => ({
        name: job.name,
        company_name: job.companyName,
        location: job.location,
        remote: job.remote,
        type: job.type,
        description: job.description,
        source_url: job.sourceUrl,
        posted: job.posted,
        userScore: job.userScore,
      })),
    [addedJobs],
  )

  const addedJobSourceUrls = useMemo(
    () => new Set(addedJobs.map((job) => String(job.sourceUrl ?? '').trim()).filter((value) => value.length > 0)),
    [addedJobs],
  )

  const logSearchLaunch = (
    launchType: 'search' | 'searchWithCommand',
    payload: Pick<ClientSearchPayload, 'query' | 'locationText' | 'start' | 'end' | 'includeRemoteJobs' | 'includeInPersonJobs' | 'includeHybridJobs' | 'userRatingMode'> & {
      command?: SearchCommand
      hiddenJobUrls?: string[]
      hiddenCompanies?: string[]
      addedJobs?: ClientSearchPayload['addedJobs']
    },
    reason: string,
  ) => {
    console.log('[client][search] launch', {
      launchType,
      reason,
      query: payload.query,
      queryLength: payload.query.trim().length,
      locationText: payload.locationText,
      start: payload.start,
      end: payload.end,
      includeRemoteJobs: payload.includeRemoteJobs,
      includeInPersonJobs: payload.includeInPersonJobs,
      includeHybridJobs: payload.includeHybridJobs,
      userRatingMode: payload.userRatingMode,
      hiddenJobCount: payload.hiddenJobUrls?.length ?? 0,
      hiddenCompanyCount: payload.hiddenCompanies?.length ?? 0,
      addedJobsCount: payload.addedJobs?.length ?? 0,
      command: payload.command,
      launchedAt: new Date().toISOString(),
    })
  }

  useEffect(() => {
    const emitSearch = (reason: string): boolean => {
      traceClientSearch('emitSearch called', {
        reason,
        connected: socket.connected,
        socketId: socket.id,
        hasSentInitialSearch: hasSentInitialSearchRef.current,
        isResumeLoading,
      })
      const persistedSettings = !hasSentInitialSearchRef.current
        ? loadClientSearchSettings()
        : null
      // a paused résumé (the switch in its popover) sends no text and is not waited for
      const matchingOn = persistedSettings ? persistedSettings.resumeMatchingEnabled !== false : isResumeMatchingEnabled
      const effectiveResumeText = !matchingOn
        ? ''
        : persistedSettings?.resumeText?.trim()
          ? persistedSettings.resumeText
          : resumeText
      const hasAttachedResume = matchingOn && (uploadedResumeName.trim().length > 0 || effectiveResumeText.trim().length > 0)
      if ((isResumeLoading && !effectiveResumeText.trim()) || (hasAttachedResume && !effectiveResumeText.trim())) {
        traceClientSearch('emitSearch skipped due to resume loading/empty extracted text', {
          hasAttachedResume,
          isResumeLoading,
          resumeTextLength: effectiveResumeText.trim().length,
          uploadedResumeName,
        })
        return false
      }

      // Companies to hide derived from filter options
      const derivedHiddenCompanies = showHiddenJobs ? [] : [...hiddenCompanies]
      if (hideApplied) {
        for (const [company, record] of Object.entries(jobStatusesByCompany)) {
          if (record.currentStatus !== 'none' && !derivedHiddenCompanies.includes(company)) {
            derivedHiddenCompanies.push(company)
          }
        }
      }
      if (hideTagColors.length > 0) {
        for (const [company, colors] of Object.entries(companyColorTagsByCompany)) {
          if (hideTagColors.some((c) => colors.includes(c)) && !derivedHiddenCompanies.includes(company)) {
            derivedHiddenCompanies.push(company)
          }
        }
      }

      const payload: ClientSearchPayload = {
        query,
        resumeText: effectiveResumeText,
        locationText,
        ...(searchDebugEnabled && selectedPromptVersion ? { promptVersionFilter: selectedPromptVersion } : {}),
        includeRemoteJobs,
        includeInPersonJobs,
        includeHybridJobs,
        userRatingMode,
        ...(userRatingMode !== 'none' ? { userRatings: userRatingsPayload } : {}),
        ...(userRatingFilter ? { userRatingFilter } : {}),
        start: searchStart,
        end: searchEnd,
        scoreWeights,
        ...(salaryBand ? { salaryBand } : {}),
        ...(salaryModel === 'flat' ? { salaryModel } : {}),
        hiddenJobUrls: showHiddenJobs ? [] : hiddenJobUrls,
        hiddenCompanies: derivedHiddenCompanies,
        prioritizedEmployerImpactCategory,
        addedJobs: addedJobsSearchPayload,
        ...(showClosedJobs ? { includeClosedJobs: true } : {}),
        ...(seniority ? { seniority: [seniority] } : {}),
        ...(middlemanFilter !== 'include' ? { middlemen: middlemanFilter } : {}),
      }

      const searchParametersSignature = JSON.stringify({
        ...payload,
        start: 0,
        end: 0,
      })
      const searchParametersChanged =
        lastSearchParametersSignatureRef.current !== null
        && lastSearchParametersSignatureRef.current !== searchParametersSignature
      lastSearchParametersSignatureRef.current = searchParametersSignature

      if (searchParametersChanged && searchStart !== 0) {
        traceClientSearch('resetting pagination before emit because search parameters changed', {
          previousStart: searchStart,
          previousEnd: searchEnd,
          itemsPerPage,
        })
        setSearchStart(0)
        setSearchEnd(itemsPerPage)
        window.history.replaceState(null, '', buildPageHash(1))
        return false
      }

      const signature = JSON.stringify(payload)
      if (lastAutoSearchSignatureRef.current === signature) {
        traceClientSearch('emitSearch skipped because signature unchanged', {
          reason,
        })
        return false
      }
      lastAutoSearchSignatureRef.current = signature

      setIsSearching(true)
      logSearchLaunch('search', payload, reason)
      traceClientSearch('emitting search payload', {
        reason,
        query: payload.query,
        queryLength: payload.query.trim().length,
        start: payload.start,
        end: payload.end,
        locationText: payload.locationText,
        includeRemoteJobs: payload.includeRemoteJobs,
        includeInPersonJobs: payload.includeInPersonJobs,
        includeHybridJobs: payload.includeHybridJobs,
        includeClosedJobs: payload.includeClosedJobs === true,
        userRatingMode: payload.userRatingMode,
        hiddenJobCount: payload.hiddenJobUrls.length,
        hiddenCompanyCount: payload.hiddenCompanies.length,
        addedJobsCount: payload.addedJobs?.length ?? 0,
      })
      socket.emit('search', payload, (ack: { total?: number; resultCount?: number; error?: string }) => {
        traceClientSearch('search ack callback invoked', {
          hasError: Boolean(ack?.error),
          error: ack?.error,
          total: ack?.total,
          resultCount: ack?.resultCount ?? -1,
        })
      })
      return true
    }

    if (!hasSentInitialSearchRef.current) {
      if (!hasSavedSearchParameters) {
        return
      }

      if (initialSearchTimerRef.current !== null) {
        window.clearTimeout(initialSearchTimerRef.current)
      }

      // Coalesce startup state hydration updates into one initial search.
      initialSearchTimerRef.current = window.setTimeout(() => {
        traceClientSearch('initial search timer fired', {
          delayMs: 250,
        })
        initialSearchTimerRef.current = null
        if (!socket.connected && !hasSentInitialSearchRef.current) {
          traceClientSearch('initial search delayed until socket connects')
          return
        }
        initialSearchResponsePendingRef.current = true
        if (emitSearch('initialHydration')) {
          hasSentInitialSearchRef.current = true
        } else {
          initialSearchResponsePendingRef.current = false
        }
      }, 250)

      return () => {
        if (initialSearchTimerRef.current !== null) {
          window.clearTimeout(initialSearchTimerRef.current)
          initialSearchTimerRef.current = null
          traceClientSearch('initial search timer cleared during cleanup')
        }
      }
    }

    if (skipNextAutoSearchRef.current) {
      skipNextAutoSearchRef.current = false
      traceClientSearch('skipping auto-search after requesting server initial results')
      return
    }

    if (lastRecalculateNonceRef.current !== recalculateNonce) {
      // "Recalculate Matches": re-send even though the payload is unchanged.
      lastRecalculateNonceRef.current = recalculateNonce
      lastAutoSearchSignatureRef.current = null
    }
    // 2026-10-17 (the owner: "the client is a bit too agressive with launching new searches on every server setting
    // change. It should wait a second or two after the user changes something"): new words, a page or Recalculate search
    // at once; any other change waits SEARCH_SETTLE_MS for the next, and each change starts the wait again.
    // 2026-12-13 (the owner: "flipping off / on the resume search doesn't cause a search refresh (sometimes)"): the résumé switch is one deliberate
    // click like a new query or a page, so it searches at once. Left among the settled settings it waited SEARCH_SETTLE_MS, any other change in that
    // time restarted the wait, and an early return of a later run (the skip flag above) cleared the pending timer without searching.
    const primary = JSON.stringify([query, searchStart, searchEnd, recalculateNonce, isSocketConnected, isResumeMatchingEnabled])
    const immediate = lastPrimarySearchRef.current !== primary
    lastPrimarySearchRef.current = primary
    if (immediate) {
      emitSearch('stateChange')
      return
    }
    const settleTimer = window.setTimeout(() => emitSearch('settingsSettled'), SEARCH_SETTLE_MS)
    return () => window.clearTimeout(settleTimer)
  }, [recalculateNonce, query, resumeText, isResumeMatchingEnabled, uploadedResumeName, isResumeLoading, isSocketConnected, locationText, searchDebugEnabled, selectedPromptVersion, includeRemoteJobs, includeInPersonJobs, includeHybridJobs, seniority, middlemanFilter, showHiddenJobs, showClosedJobs, hideApplied, hideTagColors, userRatingMode, searchStart, searchEnd, itemsPerPage, scoreWeights, salaryBand, salaryModel, hiddenJobUrls, hiddenCompanies, prioritizedEmployerImpactCategory, addedJobsSearchPayload])

  useEffect(() => {
    if (!activeJobRouteId || !isSocketConnected) {
      return
    }
    if (String(directLinkJobWrapper?.job?.source_url ?? '').trim() === activeJobRouteId) {
      return
    }
    // Already known locally (saved/scored/hidden) — no need to ask the server.
    if (interactedJobWrappers[activeJobRouteId]) {
      return
    }

    let cancelled = false
    socket.emit('job:get', {
      sourceUrl: activeJobRouteId,
      resumeText: matchedResumeText,
      locationText,
      scoreWeights,
      prioritizedEmployerImpactCategory,
    }, (response: { result?: any | null; error?: string }) => {
      if (cancelled) {
        return
      }
      if (response?.error || !response?.result) {
        console.error(response?.error ?? `Job not found: ${activeJobRouteId}`)
        return
      }
      setDirectLinkJobWrapper(response.result)
    })
    return () => {
      cancelled = true
    }
    // Only refetch when the linked job changes; scores refresh once the job shows up in regular results.
  }, [activeJobRouteId, isSocketConnected])

  useEffect(() => {
    if (activeRoute !== 'companies' || !socket.connected) {
      return
    }

    // The same wait as the jobs search for settings changes (SEARCH_SETTLE_MS); new words, a page or another company at once.
    const primary = JSON.stringify([activeCompanyName, employerDetailSearchQuery, routeSearchQueries.companies, searchStart, searchEnd, isSocketConnected, isResumeMatchingEnabled])      // the résumé switch searches at once here too (2026-12-13)
    const immediate = lastPrimaryEmployerSearchRef.current !== primary
    lastPrimaryEmployerSearchRef.current = primary
    const run = () => {
    setIsEmployerSearching(true)
    if (activeCompanyName) {
      socket.emit('company:jobs', {
        companyName: activeCompanyName,
        resumeText: matchedResumeText,
        locationText,
        scoreWeights,
        includeRemoteJobs,
        includeInPersonJobs,
        includeHybridJobs,
        ...(showClosedJobs ? { includeClosedJobs: true } : {}),
        hiddenJobUrls: showHiddenJobs ? [] : hiddenJobUrls,
        prioritizedEmployerImpactCategory,
        query: employerDetailSearchQuery.trim(),
        start: searchStart,
        end: searchEnd,
      }, (response: { results?: any[]; total?: number; totalBeforeQuery?: number; companyName?: string; employer?: RankedEmployerWrapper | null; error?: string }) => {
        if (response?.error) {
          console.error(response.error)
          setCompanyJobs([])
          setCompanyJobsTotal(0)
          setCompanyJobsTotalBeforeQuery(0)
        } else {
          const total = Number(response?.total ?? 0)
          // A page past the end (the filters or search shrank the list): back to the first page.
          if (total > 0 && searchStart >= total) {
            window.location.hash = buildPageHash(1)
          }
          setCompanyJobs(Array.isArray(response?.results) ? response.results : [])
          setCompanyJobsTotal(total)
          setCompanyJobsTotalBeforeQuery(Number(response?.totalBeforeQuery ?? total))
          setActiveEmployer(response?.employer ?? null)
        }
        setIsEmployerSearching(false)
      })
      return
    }

    socket.emit('employers:search', {
      query: routeSearchQueries.companies,
      locationText,
      includeRemoteJobs,
      includeInPersonJobs,
      includeHybridJobs,
      scoreWeights,
      ...(searchDebugEnabled && selectedPromptVersion ? { promptVersionFilter: selectedPromptVersion } : {}),
      start: searchStart,
      end: searchEnd,
      hiddenCompanies: showHiddenJobs
        ? []
        : [
            ...hiddenCompanies,
            ...Object.entries(companyColorTagsByCompany)
              .filter(([, colors]) => hideTagColors.some((color) => colors.includes(color)))
              .map(([companyName]) => companyName),
          ],
      prioritizedEmployerImpactCategory,
    }, (response: { results?: RankedEmployerWrapper[]; total?: number; error?: string }) => {
      if (response?.error) {
        console.error(response.error)
        setEmployers([])
        setEmployerTotalItems(0)
      } else {
        const results = Array.isArray(response?.results) ? response.results : []
        setEmployers(results)
        setEmployerTotalItems(typeof response?.total === 'number' ? response.total : results.length)
      }
      setIsEmployerSearching(false)
    })
    }
    if (immediate) {
      run()
      return
    }
    const settleTimer = window.setTimeout(run, SEARCH_SETTLE_MS)
    return () => window.clearTimeout(settleTimer)
  }, [activeRoute, activeCompanyName, employerDetailSearchQuery, isSocketConnected, routeSearchQueries.companies, locationText, includeRemoteJobs, includeInPersonJobs, includeHybridJobs, searchStart, searchEnd, scoreWeights, hiddenJobUrls, hiddenCompanies, showHiddenJobs, showClosedJobs, hideTagColors, companyColorTagsByCompany, searchDebugEnabled, selectedPromptVersion, prioritizedEmployerImpactCategory, resumeText, isResumeMatchingEnabled])

  const handleRunAuditAllInSearch = () => {
    const payload: ClientSearchPayload = {
      query,
      resumeText: matchedResumeText,
      locationText,
      ...(searchDebugEnabled && selectedPromptVersion ? { promptVersionFilter: selectedPromptVersion } : {}),
      includeRemoteJobs,
      includeInPersonJobs,
      includeHybridJobs,
      userRatingMode,
      ...(userRatingMode !== 'none' ? { userRatings: userRatingsPayload } : {}),
      ...(userRatingFilter ? { userRatingFilter } : {}),
      start: searchStart,
      end: searchEnd,
      scoreWeights,
      ...(salaryBand ? { salaryBand } : {}),
        ...(salaryModel === 'flat' ? { salaryModel } : {}),
      hiddenJobUrls: showHiddenJobs ? [] : hiddenJobUrls,
      hiddenCompanies: showHiddenJobs ? [] : hiddenCompanies,
      prioritizedEmployerImpactCategory,
      addedJobs: addedJobsSearchPayload,
      ...(showClosedJobs ? { includeClosedJobs: true } : {}),
      ...(seniority ? { seniority: [seniority] } : {}),
      ...(middlemanFilter !== 'include' ? { middlemen: middlemanFilter } : {}),
      command: 'AIAuditAllJobsInThisSearch',
    }

    logSearchLaunch('searchWithCommand', payload, 'auditAllInSearch')
    traceClientSearch('emitting command search payload', {
      command: payload.command,
      query: payload.query,
      start: payload.start,
      end: payload.end,
    })
    socket.emit('search', payload, (ack: { total?: number; resultCount?: number; error?: string }) => {
      traceClientSearch('command search ack callback invoked', {
        command: payload.command,
        hasError: Boolean(ack?.error),
        error: ack?.error,
        total: ack?.total,
      })
    })
  }

  const handleExportAllData = () => {
    const xml = exportAllLocalDataAsXml()
    const blob = new Blob([xml], { type: 'application/xml;charset=utf-8' })
    const objectUrl = URL.createObjectURL(blob)

    const anchor = document.createElement('a')
    anchor.href = objectUrl
    anchor.download = `job_finder_backup_${getLocalDateKey()}.xml`
    anchor.click()

    URL.revokeObjectURL(objectUrl)
  }

  const handleExportPageAsCsv = () => {
    const csvCell = (value: unknown): string => {
      const str = String(value ?? '')
      // Wrap in quotes and escape internal quotes per RFC 4180
      return `"${str.replace(/"/g, '""')}"`
    }

    const headers = [
      'Title', 'Company', 'Location', 'Remote', 'Type', 'Source URL', 'Posted',
      'Job Status', 'Status Changed At',
      'Company Tags',
      'Total Score',
      'Score: Resume', 'Score: Impact', 'Score: Location', 'Score: Freshness', 'Score: Org Health', 'Score: Quality of Life',
      'User Rating (Job)', 'User Notes (Job)',
      'Company Rating', 'Company Notes',
      'AI Org Health Score', 'AI Org Health Record Weighting (%)', 'AI Org Health Summary', 'AI Org Health Record Summary',
      'AI Impact Score', 'AI Impact Summary',
      'AI QoL Score', 'AI QoL Summary',
      'Description',
    ]

    const rows = visibleJobs.map((wrapper) => {
      const job = wrapper?.job ?? {}
      const scores = wrapper?.scores ?? {}
      const aiPayload = wrapper?.aiPayload ?? {}
      const sourceUrl = String(job.source_url ?? '').trim()
      const companyKey = normalizeCompanyName(job.company_name)

      const jobNote = sourceUrl ? userNotesByJob[sourceUrl] : undefined
      const companyNote = companyKey ? userNotesByCompany[companyKey] : undefined
      const tagColors = companyKey ? (companyColorTagsByCompany[companyKey] ?? []) : []
      const statusRecord = companyKey ? jobStatusesByCompany[companyKey] : undefined
      const auditOverride = sourceUrl ? auditResults[sourceUrl] : undefined
      const impactOverride = sourceUrl ? impactResults[sourceUrl] : undefined
      const qolOverride = sourceUrl ? qualityOfLifeResults[sourceUrl] : undefined

      const auditScore = auditOverride?.auditScore ?? aiPayload.audit?.score ?? ''
      const auditRedFlagScore = aiPayload.audit?.redFlagScore ?? ''
      const auditSummary = auditOverride?.auditText ?? aiPayload.audit?.summary ?? ''
      const auditRedFlagSummary = aiPayload.audit?.redFlagSummary ?? ''
      const impactScore = impactOverride?.ai_impact_score ?? aiPayload.impact?.score ?? ''
      const impactSummary = impactOverride?.ai_impact_summary ?? aiPayload.impact?.summary ?? ''
      const qolScore = qolOverride?.employeeQualityOfLifeScore ?? aiPayload.qualityOfLife?.score ?? ''
      const qolSummary = qolOverride?.employeeQualityOfLifeSummary ?? aiPayload.qualityOfLife?.summary ?? ''

      const totalScoreDisplay = typeof wrapper.totalScore === 'number' ? wrapper.totalScore.toFixed(4) : ''
      const fmtScore = (v: unknown) => (typeof v === 'number' ? v.toFixed(4) : '')

      return [
        csvCell(job.name),
        csvCell(job.company_name),
        csvCell(job.location),
        csvCell(job.remote),
        csvCell(job.type),
        csvCell(sourceUrl),
        csvCell(job.posted),
        csvCell(statusRecord?.currentStatus ?? 'none'),
        csvCell(statusRecord?.history?.at(-1)?.changedAt ?? ''),
        csvCell(tagColors.join(', ')),
        csvCell(totalScoreDisplay),
        csvCell(fmtScore(scores.resume)),
        csvCell(fmtScore(scores.impact)),
        csvCell(fmtScore(scores.location)),
        csvCell(fmtScore(scores.fresh)),
        csvCell(fmtScore(scores.audit)),
        csvCell(fmtScore(scores.qualityOfLife)),
        csvCell(jobNote?.userScore ?? ''),
        csvCell(jobNote?.notes ?? ''),
        csvCell(companyNote?.userScore ?? ''),
        csvCell(companyNote?.notes ?? ''),
        csvCell(auditScore),
        csvCell(auditRedFlagScore),
        csvCell(auditSummary),
        csvCell(auditRedFlagSummary),
        csvCell(impactScore),
        csvCell(impactSummary),
        csvCell(qolScore),
        csvCell(qolSummary),
        csvCell(job.description),
      ].join(',')
    })

    const csvContent = [headers.map((h) => `"${h}"`).join(','), ...rows].join('\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8' })
    const objectUrl = URL.createObjectURL(blob)

    const anchor = document.createElement('a')
    anchor.href = objectUrl
    anchor.download = `job_finder_page_${getLocalDateKey()}.csv`
    anchor.click()

    URL.revokeObjectURL(objectUrl)
  }

  const handleExportPageAsPythonTestJobs = async () => {
    const pyString = (value: unknown): string => {
      const normalized = String(value ?? '')
      return normalized
        .replace(/\\/g, '\\\\')
        .replace(/"/g, '\\"')
        .replace(/\r\n/g, '\\n')
        .replace(/\n/g, '\\n')
    }

    const pyTripleQuoted = (value: unknown): string => {
      const normalized = String(value ?? '')
      const escaped = normalized
        .replace(/\\/g, '\\\\')
        .replace(/"""/g, '\\"\\"\\"')
      return escaped.length > 0 ? escaped : 'No description available.'
    }

    const toScore = (value: unknown): number => {
      const parsed = Number(value)
      if (!Number.isFinite(parsed)) {
        return 0
      }
      return Math.max(0, Math.min(100, Math.round(parsed)))
    }

    const hasMeaningfulData = (score: unknown, summary: unknown): boolean => {
      const parsedScore = Number(score)
      if (Number.isFinite(parsedScore)) {
        return true
      }
      return String(summary ?? '').trim().length > 0
    }

    const lines: string[] = []
    let includedCount = 0

    for (const wrapper of visibleJobs) {
      const job = wrapper?.job ?? {}
      const aiPayload = wrapper?.aiPayload ?? {}
      const sourceUrl = String(job.source_url ?? '').trim()

      const auditOverride = sourceUrl ? auditResults[sourceUrl] : undefined
      const impactOverride = sourceUrl ? impactResults[sourceUrl] : undefined
      const qolOverride = sourceUrl ? qualityOfLifeResults[sourceUrl] : undefined

      const auditScoreRaw = auditOverride?.auditScore ?? aiPayload?.audit?.score
      const impactScoreRaw = impactOverride?.ai_impact_score ?? aiPayload?.impact?.score
      const qolScoreRaw = qolOverride?.employeeQualityOfLifeScore ?? aiPayload?.qualityOfLife?.score

      const auditSummaryRaw = auditOverride?.auditText ?? aiPayload?.audit?.summary
      const impactSummaryRaw = impactOverride?.ai_impact_summary ?? aiPayload?.impact?.summary
      const qolSummaryRaw = qolOverride?.employeeQualityOfLifeSummary ?? aiPayload?.qualityOfLife?.summary

      const hasAudit = hasMeaningfulData(auditScoreRaw, auditSummaryRaw)
      const hasImpact = hasMeaningfulData(impactScoreRaw, impactSummaryRaw)
      const hasQol = hasMeaningfulData(qolScoreRaw, qolSummaryRaw)

      if (!hasAudit || !hasImpact || !hasQol) {
        continue
      }

      includedCount += 1
      lines.push(
        '    TestJob(',
        `        company="${pyString(job.company_name)}",`,
        `        impact_score=${toScore(impactScoreRaw)},`,
        `        qol_score=${toScore(qolScoreRaw)},`,
        `        audit_score=${toScore(auditScoreRaw)},`,
        `        title="${pyString(job.name)}",`,
        `        location="${pyString(job.location)}",`,
        `        source_url="${pyString(job.source_url)}",`,
        `        source="${pyString(job.source)}",`,
        '        description=(',
        `            """${pyTripleQuoted(job.description)}"""`,
        '        ),',
        '    ),',
        '',
      )
    }

    if (includedCount === 0) {
      window.alert('No visible page jobs had all AI scoring fields populated.')
      return
    }

    const output = lines.join('\n').trimEnd()

    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(output)
      } else {
        throw new Error('Clipboard API unavailable')
      }
      window.alert(`Copied ${includedCount} TestJob block(s) to clipboard.`)
    } catch {
      const textArea = document.createElement('textarea')
      textArea.value = output
      textArea.style.position = 'fixed'
      textArea.style.opacity = '0'
      document.body.appendChild(textArea)
      textArea.focus()
      textArea.select()
      document.execCommand('copy')
      document.body.removeChild(textArea)
      window.alert(`Copied ${includedCount} TestJob block(s) to clipboard.`)
    }
  }

  const handleImportAllData = async (xmlText: string) => {
    const result = importAllLocalDataFromXml(xmlText)
    if (!result.ok) {
      window.alert(result.message)
      return
    }

    const importedSettings = loadClientSearchSettings()
    const importedNotes = loadAllUserNotes()

    setQuery(importedSettings.query)
    setRouteSearchQueries((prev) => ({ ...prev, jobs: importedSettings.query }))
    setLocationText(importedSettings.locationText)
    setResumeText(importedSettings.resumeText)
    setUploadedResumeName(importedSettings.uploadedResumeName)
    setIsResumeMatchingEnabled(importedSettings.resumeMatchingEnabled !== false)
    setUserRatingMode(importedSettings.userRatingMode)
    setIncludeRemoteJobs(importedSettings.includeRemoteJobs)
    setIncludeInPersonJobs(importedSettings.includeInPersonJobs ?? true)
    setIncludeHybridJobs(importedSettings.includeHybridJobs ?? true)
    setSeniority(importedSettings.seniority ?? null)
    setMiddlemanFilter(importedSettings.middlemen ?? 'include')
    setScoreWeights(snapScoreWeights(importedSettings.scoreWeights))

    setUserNotesByJob(importedNotes.perJob)
    setUserNotesByCompany(importedNotes.perCompany)
    setCompanyColorTagsByCompany(loadCompanyColorTagsByCompany())
    setJobStatusesByCompany(loadJobStatusesByCompany())
    setSavedJobIds(loadSavedJobIds())
    setAddedJobs(loadAddedJobs())
    setDailyNoteAddsByDay(loadUserNotesDailyActivity())
    setJobsViewedByDay(loadJobsViewedDailyActivity())
    setCommentsWrittenByDay(loadCommentsWrittenDailyActivity())
    setUserCreatedJobsByDay(loadUserCreatedJobsDailyActivity())
    setDailyScoreBreakdownByDay(loadDailyScoreBreakdownByDay())

    window.alert(result.message)
  }

  /** Reads the file into the search; returns a note for the résumé chooser when it got (almost) no text, else ''. */
  const onResumeUpload = async (file: File): Promise<string> => {
    setUploadedResumeName(file.name)
    setIsResumeLoading(true)

    try {
      const extractedText = await extractTextFromFile(file)
      const notice = resumeReadNotice(extractedText, file.name)
      if (!extractedText.trim()) {
        setUploadedResumeName('')
        setResumeText('')
        return notice
      }
      setResumeText(extractedText)
      return notice
    } catch (error) {
      console.error('Failed to parse resume file:', error)
      setUploadedResumeName('')
      setResumeText('')
      return ''
    } finally {
      setIsResumeLoading(false)
    }
  }

  /** Takes the résumé out of the search and this browser (both résumé popovers; a visitor's ask, 2026-10-10). */
  const onResumeClear = () => {
    setUploadedResumeName('')
    setResumeText('')
    setIsResumeMatchingEnabled(true)      // a résumé uploaded later starts active
  }

  const handleAddJob = (draft: AddedJobDraft) => {
    const normalizedName = draft.name.trim()
    const normalizedCompany = draft.companyName.trim()
    if (!normalizedName || !normalizedCompany) {
      return
    }

    const normalizedLocation = draft.location.trim() || 'Unknown'
    const normalizedRemote = draft.remote.trim() || 'Unknown'
    const normalizedType = draft.type.trim() || 'Unknown'
    const normalizedDescription = draft.description.trim()
    const generatedId = `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`
    const normalizedSourceUrl = draft.sourceUrl.trim() || `local://added-job/${generatedId}`
    const userScore = Number.isFinite(Number(draft.userScore))
      ? Math.max(0, Math.min(100, Math.round(Number(draft.userScore))))
      : null

    const nextJob: AddedLocalJob = {
      id: generatedId,
      name: normalizedName,
      companyName: normalizedCompany,
      location: normalizedLocation,
      remote: normalizedRemote,
      type: normalizedType,
      description: normalizedDescription,
      sourceUrl: normalizedSourceUrl,
      posted: new Date().toISOString(),
      userScore,
    }

    const nextAddedJobs = saveAddedJobs([...addedJobs, nextJob])
    setAddedJobs(nextAddedJobs)
    setUserCreatedJobsByDay(incrementUserCreatedJobsToday(1))
    awardDailyScore(100)

    if (userScore !== null) {
      const updatedNotes = saveUserNote(normalizedSourceUrl, { notes: '', userScore })
      setUserNotesByJob(updatedNotes.perJob)
      setUserNotesByCompany(updatedNotes.perCompany)
      setSavedJobIds((prev) => (prev.includes(normalizedSourceUrl) ? prev : [...prev, normalizedSourceUrl]))
    }
  }

  const handleSaveUserCreatedJobDetails = (
    sourceUrl: string,
    updates: {
      name: string
      companyName: string
      location: string
      remote: string
      type: string
      description: string
    },
  ) => {
    const normalizedSourceUrl = String(sourceUrl ?? '').trim()
    if (!normalizedSourceUrl) {
      return
    }

    let didUpdate = false
    const next = addedJobs.map((job) => {
      if (String(job.sourceUrl ?? '').trim() !== normalizedSourceUrl) {
        return job
      }

      didUpdate = true
      return {
        ...job,
        name: updates.name.trim() || job.name,
        companyName: updates.companyName.trim() || job.companyName,
        location: updates.location.trim() || 'Unknown',
        remote: updates.remote.trim() || 'Unknown',
        type: updates.type.trim() || 'Unknown',
        description: updates.description.trim(),
      }
    })

    if (!didUpdate) {
      return
    }

    const normalized = saveAddedJobs(next)
    setAddedJobs(normalized)
  }

  const handleAuditRequest = (
    key: { source_url?: string; name?: string; company_name?: string },
    onResult: (result: { auditScore: number; auditText: string; error?: string }) => void,
  ) => {
    socket.emit('job:audit', key, onResult)
  }

  const handleRerollAiRequest = (
    key: { source_url?: string; name?: string; company_name?: string },
    onResult: (result: { auditScore: number; auditText: string; error?: string }) => void,
  ) => {
    socket.emit('job:reroll-ai', key, onResult)
  }

  const cacheJobWrapperBySourceUrl = (sourceUrl?: string) => {
    const normalized = String(sourceUrl ?? '').trim()
    if (!normalized) {
      return
    }

    const wrapper = jobs.find((candidate) => String(candidate?.job?.source_url ?? '').trim() === normalized)
      ?? interactedJobWrappers[normalized]
      ?? (String(directLinkJobWrapper?.job?.source_url ?? '').trim() === normalized ? directLinkJobWrapper : null)
    if (!wrapper) {
      return
    }

    setInteractedJobWrappers((prev) => ({ ...prev, [normalized]: wrapper }))
  }

  const cacheJobWrappersByCompany = (companyName?: string) => {
    const normalizedCompany = normalizeCompanyName(companyName)
    if (!normalizedCompany) {
      return
    }

    const matchingWrappers = jobs.filter((wrapper) => normalizeCompanyName(wrapper?.job?.company_name) === normalizedCompany)
    if (matchingWrappers.length === 0) {
      return
    }

    setInteractedJobWrappers((prev) => {
      const next = { ...prev }
      for (const wrapper of matchingWrappers) {
        const sourceUrl = String(wrapper?.job?.source_url ?? '').trim()
        if (sourceUrl) {
          next[sourceUrl] = wrapper
        }
      }
      return next
    })
  }

  const handleHideJob = (jobUrl?: string) => {
    const normalized = String(jobUrl ?? '').trim()
    if (!normalized) {
      return
    }

    cacheJobWrapperBySourceUrl(normalized)
    setHiddenJobUrls((prev) => (prev.includes(normalized) ? prev : [...prev, normalized]))
    setSavedJobIds((prev) => prev.filter((jobId) => jobId !== normalized))
  }

  const handleShowJob = (jobUrl?: string) => {
    const normalized = String(jobUrl ?? '').trim()
    if (!normalized) {
      return
    }

    setHiddenJobUrls((prev) => prev.filter((jobId) => jobId !== normalized))
  }

  const handleHideCompany = (companyName?: string) => {
    const normalized = normalizeCompanyName(companyName)
    if (!normalized) {
      return
    }

    cacheJobWrappersByCompany(normalized)
    setHiddenCompanies((prev) => (prev.includes(normalized) ? prev : [...prev, normalized]))

    setSavedJobIds((prev) => prev.filter((jobId) => {
      const savedWrapper = jobs.find(
        (wrapper) => String(wrapper?.job?.source_url ?? '').trim() === jobId,
      )
      const savedCompanyName = normalizeCompanyName(savedWrapper?.job?.company_name)
      return !savedCompanyName || savedCompanyName !== normalized
    }))
  }

  const handleShowCompany = (companyName?: string) => {
    const normalized = normalizeCompanyName(companyName)
    if (!normalized) {
      return
    }

    setHiddenCompanies((prev) => prev.filter((company) => company !== normalized))
  }

  const handleSetJobStatus = (companyName?: string, nextStatus?: JobStatus) => {
    const normalized = String(companyName ?? '').trim()
    if (!normalized || !nextStatus) return
    setJobStatusesByCompany((prev) => setJobStatusByCompany(prev, normalized, nextStatus))
  }

  const handleToggleHighlightJob = (jobUrl?: string) => {
    const normalized = String(jobUrl ?? '').trim()
    if (!normalized) {
      return
    }

    cacheJobWrapperBySourceUrl(normalized)
    setSavedJobIds((prev) => (
      prev.includes(normalized)
        ? prev.filter((jobId) => jobId !== normalized)
        : [...prev, normalized]
    ))
  }

  const awardDailyScore = (points: number) => {
    if (!Number.isFinite(points) || points <= 0) {
      return
    }

    setDailyNoteAddsByDay(incrementUserNotesAddedToday(points))
    setDailyScoreBreakdownByDay(loadDailyScoreBreakdownByDay())
  }

  const handleAwardReadCompletion = (sourceUrl?: string) => {
    const normalizedSourceUrl = String(sourceUrl ?? '').trim()
    if (!normalizedSourceUrl) {
      return
    }

    setJobsViewedByDay(incrementJobsViewedToday(normalizedSourceUrl))
    setDailyScoreBreakdownByDay(loadDailyScoreBreakdownByDay())

    if (readBonusAwardedJobUrls.includes(normalizedSourceUrl)) {
      return
    }

    setReadBonusAwardedJobUrls((prev) => (
      prev.includes(normalizedSourceUrl) ? prev : [...prev, normalizedSourceUrl]
    ))
    awardDailyScore(10)
  }

  const trackCommentWritten = () => {
    setCommentsWrittenByDay(incrementCommentsWrittenToday(1))
    setDailyScoreBreakdownByDay(loadDailyScoreBreakdownByDay())
  }

  const handleSaveUserNote = (sourceUrl: string, note: UserJobNote) => {
    cacheJobWrapperBySourceUrl(sourceUrl)
    // A score given or raised saves the job (the Saved list holds only saved jobs, so it can be removed).
    const previousScore = userNotesByJob[sourceUrl]?.userScore
    if (Number.isFinite(note.userScore) && !(Number.isFinite(previousScore) && Number(note.userScore) <= Number(previousScore))) {
      setSavedJobIds((prev) => (prev.includes(sourceUrl) ? prev : [...prev, sourceUrl]))
    }
    const hadExistingContent = hasNoteContent(userNotesByJob[sourceUrl])
    const hasNextContent = hasNoteContent(note)
    const previousText = String(userNotesByJob[sourceUrl]?.notes ?? '').trim()
    const nextText = String(note.notes ?? '').trim()
    const updated = saveUserNote(sourceUrl, note)
    setUserNotesByJob(updated.perJob)
    setUserNotesByCompany(updated.perCompany)

    if (nextText.length > 0 && nextText !== previousText) {
      trackCommentWritten()
    }

    if (!hadExistingContent && hasNextContent) {
      awardDailyScore(50)
    }
  }

  const handleClearUserNote = (sourceUrl: string) => {
    const updated = deleteUserNote(sourceUrl)
    setUserNotesByJob(updated.perJob)
    setUserNotesByCompany(updated.perCompany)
  }

  const handleSaveCompanyNote = (companyName: string, note: UserJobNote) => {
    cacheJobWrappersByCompany(companyName)
    const hadExistingContent = hasNoteContent(userNotesByCompany[normalizeCompanyName(companyName)])
    const hasNextContent = hasNoteContent(note)
    const previousText = String(userNotesByCompany[normalizeCompanyName(companyName)]?.notes ?? '').trim()
    const nextText = String(note.notes ?? '').trim()
    const updated = saveCompanyNote(companyName, note)
    setUserNotesByJob(updated.perJob)
    setUserNotesByCompany(updated.perCompany)

    if (nextText.length > 0 && nextText !== previousText) {
      trackCommentWritten()
    }

    if (!hadExistingContent && hasNextContent) {
      awardDailyScore(50)
    }
  }

  const handleClearCompanyNote = (companyName: string) => {
    const updated = deleteCompanyNote(companyName)
    setUserNotesByJob(updated.perJob)
    setUserNotesByCompany(updated.perCompany)
  }

  const handleSetCompanyColorTags = (companyName: string, colors: CompanyTagColor[]) => {
    const updated = saveCompanyColorTags(companyName, colors)
    setCompanyColorTagsByCompany(updated)
  }

  void setOpenAiCorpusSignal
  void setHideApplied
  void handleRunAuditAllInSearch
  void handleExportPageAsPythonTestJobs
  void handleAddJob

  const isHiddenWrapper = (wrapper: any): boolean => {
    const jobUrl = String(wrapper?.job?.source_url ?? '').trim()
    const companyName = normalizeCompanyName(wrapper?.job?.company_name)
    return Boolean((jobUrl && hiddenJobUrls.includes(jobUrl)) || (companyName && hiddenCompanies.includes(companyName)))
  }

  const hasUserScore = (wrapper: any): boolean => {
    const jobUrl = String(wrapper?.job?.source_url ?? '').trim()
    const companyName = normalizeCompanyName(wrapper?.job?.company_name)
    const jobScore = jobUrl ? userNotesByJob[jobUrl]?.userScore : null
    const companyScore = companyName ? userNotesByCompany[companyName]?.userScore : null
    return Number.isFinite(jobScore) || Number.isFinite(companyScore)
  }

  const getWrapperUserScore = (wrapper: any): number => {
    const jobUrl = String(wrapper?.job?.source_url ?? '').trim()
    const companyName = normalizeCompanyName(wrapper?.job?.company_name)
    const jobScore = jobUrl ? userNotesByJob[jobUrl]?.userScore : null
    if (typeof jobScore === 'number' && Number.isFinite(jobScore)) {
      return jobScore
    }

    const companyScore = companyName ? userNotesByCompany[companyName]?.userScore : null
    return typeof companyScore === 'number' && Number.isFinite(companyScore) ? companyScore : -1
  }

  const matchesPreferredCause = (wrapper: any): boolean => {
    if (!prioritizedEmployerImpactCategory) {
      return false
    }
    return Array.isArray(wrapper?.employerImpactCategories)
      && wrapper.employerImpactCategories.includes(prioritizedEmployerImpactCategory)
  }

  const sortCustomJobList = (wrappers: any[]): any[] => (
    [...wrappers].sort((left, right) => {
      const causeDelta = Number(matchesPreferredCause(right)) - Number(matchesPreferredCause(left))
      if (causeDelta !== 0) {
        return causeDelta
      }
      return getWrapperUserScore(right) - getWrapperUserScore(left)
    })
  )

  const getWrapperTotalAiScore = (wrapper: any): number => (
    Number.isFinite(wrapper?.totalScore) ? Number(wrapper.totalScore) : -1
  )

  // Saved Jobs tab: highest user score first; ties broken by total AI score (both descending).
  const sortSavedJobsByUserScore = (wrappers: any[]): any[] => (
    [...wrappers].sort((left, right) => {
      const userScoreDelta = getWrapperUserScore(right) - getWrapperUserScore(left)
      if (userScoreDelta !== 0) {
        return userScoreDelta
      }
      return getWrapperTotalAiScore(right) - getWrapperTotalAiScore(left)
    })
  )

  const wrapperMatchesLocalSearch = (wrapper: any, searchText: string): boolean => {
    const normalizedSearchText = searchText.trim().toLowerCase()
    if (!normalizedSearchText) {
      return true
    }

    const searchableText = [
      wrapper?.job?.name,
      wrapper?.job?.company_name,
      wrapper?.job?.location,
      wrapper?.job?.remote,
      wrapper?.job?.type,
      wrapper?.job?.description,
      wrapper?.job?.ai_summary,
    ].map((value) => String(value ?? '').toLowerCase()).join(' ')

    return normalizedSearchText.split(/\s+/).every((term) => searchableText.includes(term))
  }

  const findWrapperBySourceUrl = (sourceUrl?: string): any | null => {
    const normalized = String(sourceUrl ?? '').trim()
    if (!normalized) {
      return null
    }
    return interactedJobWrappers[normalized]
      ?? jobs.find((wrapper) => String(wrapper?.job?.source_url ?? '').trim() === normalized)
      ?? (String(directLinkJobWrapper?.job?.source_url ?? '').trim() === normalized ? directLinkJobWrapper : null)
  }

  const interactedJobList = Object.values(interactedJobWrappers)
  const activeSearchText = activeRoute === 'jobs'
    ? query
    : activeRoute === 'companies' && activeCompanyName
      ? employerDetailSearchQuery
      : (routeSearchQueries[activeRoute] ?? '')

  // Saved jobs only: scoring a job saves it (handleSaveUserNote), so the user can remove it again.
  const savedJobs = Array.from(new Map(
    savedJobIds
      .map((jobId) => [jobId, findWrapperBySourceUrl(jobId)] as const)
      .filter(([sourceUrl, wrapper]) => sourceUrl.length > 0 && Boolean(wrapper)),
  ).values())

  const visibleJobsFiltered = showHiddenJobs ? jobs : jobs.filter((wrapper) => !isHiddenWrapper(wrapper))

  const routeJobs = activeRoute === 'companies' && activeCompanyName
    ? companyJobs
    : activeRoute === 'saved-employers'
    ? []
    : activeRoute === 'saved'
    ? savedJobs
    : activeRoute === 'scored'
      ? interactedJobList.filter(hasUserScore)
      : activeRoute === 'hidden'
        ? interactedJobList.filter(isHiddenWrapper)
        : visibleJobsFiltered

  // Jobs and an employer's jobs are filtered server-side; saved jobs always shows every saved job.
  const locallyFilteredRouteJobs = activeRoute === 'jobs' || activeRoute === 'saved' || (activeRoute === 'companies' && activeCompanyName)
    ? routeJobs
    : routeJobs.filter((wrapper) => wrapperMatchesLocalSearch(wrapper, activeSearchText))

  const sortedRouteJobs = activeRoute === 'jobs'
    ? locallyFilteredRouteJobs
    : activeRoute === 'saved'
      ? sortSavedJobsByUserScore(locallyFilteredRouteJobs)
      : sortCustomJobList(locallyFilteredRouteJobs)

  const activeRouteWrapper = activeJobRouteId ? findWrapperBySourceUrl(activeJobRouteId) : null
  const visibleJobs = activeRouteWrapper
    && !sortedRouteJobs.some((wrapper) => String(wrapper?.job?.source_url ?? '').trim() === activeJobRouteId)
      ? [activeRouteWrapper, ...sortedRouteJobs]
      : sortedRouteJobs

  const hasVisibleResults = activeRoute === 'companies' && !activeCompanyName
    ? employers.length > 0
    : activeRoute === 'saved-employers'
      ? savedEmployers.length > 0
    : visibleJobs.length > 0
  const hasTextQuery = activeSearchText.trim().length > 0
  // Search and its filtering UI only apply to Jobs; Saved Jobs always shows every saved job.
  const isJobsRoute = activeRoute === 'jobs'
  const isEmployerBrowseRoute = activeRoute === 'companies' && !activeCompanyName
  const isEmployerDetailRoute = activeRoute === 'companies' && Boolean(activeCompanyName)
  const isSearchRoute = isJobsRoute || isEmployerBrowseRoute || isEmployerDetailRoute

  const jobsWithUserNotesCount = visibleJobs.reduce((count, wrapper) => {
    const jobUrl = String(wrapper?.job?.source_url ?? '').trim()
    const companyName = normalizeCompanyName(wrapper?.job?.company_name)
    const hasJobNote = jobUrl ? hasNoteContent(userNotesByJob[jobUrl]) : false
    const hasCompanyNote = companyName ? hasNoteContent(userNotesByCompany[companyName]) : false
    return hasJobNote || hasCompanyNote ? count + 1 : count
  }, 0)

  const userNotesCoveragePercent = visibleJobs.length > 0
    ? Math.round((jobsWithUserNotesCount / visibleJobs.length) * 100)
    : 0

  const userScoreValues = visibleJobs
    .map((wrapper) => {
      const jobUrl = String(wrapper?.job?.source_url ?? '').trim()
      const companyName = normalizeCompanyName(wrapper?.job?.company_name)
      const jobScore = jobUrl ? userNotesByJob[jobUrl]?.userScore : null
      if (typeof jobScore === 'number' && Number.isFinite(jobScore)) {
        return jobScore
      }

      const companyScore = companyName ? userNotesByCompany[companyName]?.userScore : null
      if (typeof companyScore === 'number' && Number.isFinite(companyScore)) {
        return companyScore
      }

      return null
    })
    .filter((score): score is number => typeof score === 'number' && Number.isFinite(score))

  const todayScorePoints = dailyNoteAddsByDay[getLocalDateKey()] ?? 0
  const todayJobsViewed = jobsViewedByDay[getLocalDateKey()] ?? 0
  const todayCommentsWritten = commentsWrittenByDay[getLocalDateKey()] ?? 0
  const todayUserCreatedJobs = userCreatedJobsByDay[getLocalDateKey()] ?? 0
  const debugStatusSummary = globalDebugCoverage?.debugStatuses?.length
    ? globalDebugCoverage.debugStatuses
      .map((status) => `${status.label} ${status.count.toLocaleString()} (${status.pct.toFixed(1)}%)`)
      .join(' · ')
    : ''
  const sourceBreakdown = globalDebugCoverage?.sourceBreakdown ?? []
  const missingDescriptionSources = globalDebugCoverage?.missingDescriptionSources ?? []
  const scrapeLoad = globalDebugCoverage?.scrapeLoad
  const cacheLoadSources = scrapeLoad?.cacheSources ?? []
  const sourceLoadSources = scrapeLoad?.sourceSources ?? []
  const urlCache = scrapeLoad?.urlCache
  const scraperUrlTraversal = scrapeLoad?.scraperUrlTraversal ?? []
  const cacheIo = globalDebugCoverage?.cacheIo
  const cacheIoRows = cacheIo?.rows ?? []
  const cacheDatabaseSchema = globalDebugCoverage?.cacheDatabaseSchema
  const cacheDatabaseSchemaTables = cacheDatabaseSchema?.tables ?? []
  const aiSummaryLength = globalDebugCoverage?.aiOverall?.summaryLength
  const aiScores = globalDebugCoverage?.aiOverall?.scores
  const aiCompanyReviewsCount = globalDebugCoverage?.aiOverall?.companyReviewsCount ?? 0
  const employerConcentration = globalDebugCoverage?.employerConcentration
  const employerCurvePoints = employerConcentration?.curvePoints ?? []
  const topEmployers = employerConcentration?.topEmployers ?? []
  const topEmployerSummary = topEmployers.length > 0
    ? topEmployers.slice(0, 10)
    : []
  const sourceStatsRows = useMemo(() => buildSourceStatsRows(globalDebugCoverage), [globalDebugCoverage])
  const sortedSourceStatsRows = useMemo(() => {
    const dirMultiplier = sourceStatsSortDir === 'asc' ? 1 : -1
    return [...sourceStatsRows].sort((a, b) => {
      const aValue = a[sourceStatsSortKey]
      const bValue = b[sourceStatsSortKey]
      if (aValue === null && bValue === null) {
        return a.label.localeCompare(b.label)
      }
      if (aValue === null) return 1
      if (bValue === null) return -1
      if (aValue === bValue) return a.label.localeCompare(b.label)
      return aValue < bValue ? -dirMultiplier : dirMultiplier
    })
  }, [sourceStatsRows, sourceStatsSortKey, sourceStatsSortDir])
  const handleSourceStatsSort = (key: SourceStatsSortKey) => {
    setSourceStatsSortKey((currentKey) => {
      if (currentKey === key) {
        setSourceStatsSortDir((currentDir) => (currentDir === 'desc' ? 'asc' : 'desc'))
        return currentKey
      }
      setSourceStatsSortDir('desc')
      return key
    })
  }
  const renderSourceStatsSortHeader = (key: SourceStatsSortKey, title: string) => (
    <th scope="col">
      <button
        type="button"
        className="app-debug-source-stats__sort-btn"
        onClick={() => handleSourceStatsSort(key)}
      >
        {title}{sourceStatsSortKey === key ? (sourceStatsSortDir === 'desc' ? ' ▼' : ' ▲') : ''}
      </button>
    </th>
  )
  const renderDistribution = (distribution: Array<{ label: string; pct: number }>) => (
    distribution
      .map((bucket) => `${bucket.label}:${bucket.pct.toFixed(1)}%`)
      .join(', ')
  )
  const debugStatsText = useMemo(() => {
    if (!globalDebugCoverage || totalJobsInDb <= 0) {
      return ''
    }

    const lines: string[] = [
      'VOLUNTEERING FOR GOOD DEBUG STATS',
      '',
      `Total jobs in database: ${totalJobsInDb.toLocaleString()}`,
      `Coverage: audit ${globalDebugCoverage.withAuditScoreCount.toLocaleString()} (${globalDebugCoverage.withAuditScorePct.toFixed(1)}%), impact ${globalDebugCoverage.withImpactScoreCount.toLocaleString()} (${globalDebugCoverage.withImpactScorePct.toFixed(1)}%), qol ${globalDebugCoverage.withQolScoreCount.toLocaleString()} (${globalDebugCoverage.withQolScorePct.toFixed(1)}%), badge-eligible ${globalDebugCoverage.eligibleForBadgeCount.toLocaleString()} (${globalDebugCoverage.eligibleForBadgePct.toFixed(1)}%), classification ${globalDebugCoverage.withClassificationCount.toLocaleString()} (${globalDebugCoverage.withClassificationPct.toFixed(1)}% of eligible), missing descriptions ${globalDebugCoverage.missingDescriptionCount.toLocaleString()} (${globalDebugCoverage.missingDescriptionPct.toFixed(1)}%), geocoded ${globalDebugCoverage.geocodedCount.toLocaleString()} (${globalDebugCoverage.geocodedPct.toFixed(1)}%)`,
    ]

    if (scrapeLoad) {
      lines.push('')
      lines.push('SCRAPE LOAD ORIGIN')
      lines.push(`Jobs loaded from component cache: ${scrapeLoad.jobsFromCacheCount.toLocaleString()} (${scrapeLoad.jobsFromCachePct.toFixed(1)}%)`)
      lines.push(`Jobs loaded from fresh source fetches: ${scrapeLoad.jobsFromSourceCount.toLocaleString()} (${scrapeLoad.jobsFromSourcePct.toFixed(1)}%)`)
      if (cacheLoadSources.length > 0) {
        lines.push('')
        lines.push('Loaded from component cache by source:')
        lines.push(...formatDebugTextLines(cacheLoadSources))
      }
      if (sourceLoadSources.length > 0) {
        lines.push('')
        lines.push('Loaded from fresh source fetches by source:')
        lines.push(...formatDebugTextLines(sourceLoadSources))
      }
    }

    if (urlCache && urlCache.totalLookups > 0) {
      lines.push('')
      lines.push('URL CACHE LOOKUPS')
      lines.push(`Total lookups: ${urlCache.totalLookups.toLocaleString()}`)
      lines.push(`Hits: ${urlCache.hits.toLocaleString()} (${urlCache.hitPct.toFixed(1)}%)`)
      lines.push(`Misses: ${urlCache.misses.toLocaleString()} (${urlCache.missPct.toFixed(1)}%)`)
      if (urlCache.missSources.length > 0) {
        lines.push('')
        lines.push('Miss-heavy sources:')
        lines.push(...formatDebugTextLines(urlCache.missSources, '% of misses'))
      }
      if (urlCache.hitSources.length > 0) {
        lines.push('')
        lines.push('Hit sources:')
        lines.push(...formatDebugTextLines(urlCache.hitSources, '% of hits'))
      }
    }

    if (cacheIo && cacheIoRows.length > 0) {
      lines.push('')
      lines.push('CACHE AND DATABASE I/O')
      lines.push(
        `Reads: ${cacheIo.totalReadOps.toLocaleString()} (cache ${cacheIo.totalCacheReadOps.toLocaleString()}, database ${cacheIo.totalDatabaseReadOps.toLocaleString()})`,
      )
      lines.push(`Writes: ${cacheIo.totalWriteOps.toLocaleString()}`)
      lines.push('')
      lines.push('Path | Kind | Backend | DB source file | Reads | Hits | Misses | Writes | Hybrid flow')
      lines.push('--- | --- | --- | --- | ---: | ---: | ---: | ---: | ---')
      for (const row of cacheIoRows) {
        const hybrid = `dbHit ${row.hybridFlow.dbReadHits.toLocaleString()}, dbMiss ${row.hybridFlow.dbReadMisses.toLocaleString()}, jsonFallback ${row.hybridFlow.legacyReadHits.toLocaleString()}, hydrateToDb ${row.hybridFlow.dbHydrateWrites.toLocaleString()}, directDbWrite ${row.hybridFlow.dbDirectWrites.toLocaleString()}`
        lines.push(
          `${row.path} | ${row.kind} | ${row.backend} | ${row.dbSourceFile || 'n/a'} | ${row.readOps.toLocaleString()} | ${row.readHits.toLocaleString()} | ${row.readMisses.toLocaleString()} | ${row.writeOps.toLocaleString()} | ${hybrid}`,
        )
      }
    }

    if (cacheDatabaseSchema && cacheDatabaseSchemaTables.length > 0) {
      lines.push('')
      lines.push('CACHE DATABASE SCHEMA')
      lines.push(`Database file: ${cacheDatabaseSchema.databaseFile}`)
      lines.push('')
      lines.push('Table | Type | Rows | Columns | Keys')
      lines.push('--- | --- | ---: | --- | ---')
      for (const table of cacheDatabaseSchemaTables) {
        const columnsText = table.columns.length > 0
          ? table.columns.map((column) => formatSchemaColumn(column)).join('; ')
          : 'n/a'
        const keysText = table.keys.length > 0
          ? table.keys.map((key) => formatSchemaKey(key)).join('; ')
          : 'n/a'
        const rowCountText = table.rowCount === null ? 'n/a' : table.rowCount.toLocaleString()
        lines.push(`${table.name} | ${table.tableType} | ${rowCountText} | ${columnsText} | ${keysText}`)
      }
    }

    if (scraperUrlTraversal.length > 0) {
      lines.push('')
      lines.push('SCRAPER URL TRAVERSAL')
      for (const source of scraperUrlTraversal) {
        const planned = source.plannedUrlCount
        const visited = source.actualUrlCount
        const pctOfPlan = source.actualVsPlannedPct
        const plannedText = planned !== null
          ? planned.toLocaleString()
          : 'unknown'
        const pctText = pctOfPlan !== null
          ? `${pctOfPlan.toFixed(1)}%`
          : 'n/a'
        lines.push(
          `${source.label}: visited ${visited.toLocaleString()} / planned ${plannedText} (${pctText}) · stop ${source.stopReason}`,
        )
      }
    }

    if (sourceBreakdown.length > 0) {
      lines.push('')
      lines.push('TOTAL JOBS BY SOURCE')
      lines.push(...formatDebugTextLines(sourceBreakdown))
    }

    if (missingDescriptionSources.length > 0) {
      lines.push('')
      lines.push('SCRAPERS MISSING DESCRIPTIONS')
      lines.push(...formatDebugTextLines(missingDescriptionSources))
    }

    if (globalDebugCoverage.debugStatuses.length > 0) {
      lines.push('')
      lines.push('DEBUG FLAGS')
      lines.push(...formatDebugTextLines(globalDebugCoverage.debugStatuses))
    }

    if (aiSummaryLength) {
      lines.push('')
      lines.push('AI SUMMARY COVERAGE')
      lines.push(`Company reviews with AI data: ${aiCompanyReviewsCount.toLocaleString()}`)
      lines.push(`Average summary length overall: ${aiSummaryLength.overallAvgWords.toFixed(1)} words / ${aiSummaryLength.overallAvgChars.toFixed(1)} chars`)
      lines.push(`Audit summary avg: ${aiSummaryLength.auditAvgWords.toFixed(1)} words / ${aiSummaryLength.auditAvgChars.toFixed(1)} chars`)
      lines.push(`Impact summary avg: ${aiSummaryLength.impactAvgWords.toFixed(1)} words / ${aiSummaryLength.impactAvgChars.toFixed(1)} chars`)
      lines.push(`QOL summary avg: ${aiSummaryLength.qolAvgWords.toFixed(1)} words / ${aiSummaryLength.qolAvgChars.toFixed(1)} chars`)
    }

    if (aiScores) {
      lines.push('')
      lines.push('AI SCORE DISTRIBUTIONS')
      lines.push(`Average scores: audit ${aiScores.audit.avg.toFixed(1)}, impact ${aiScores.impact.avg.toFixed(1)}, qol ${aiScores.qol.avg.toFixed(1)}`)
      lines.push(`Audit distribution: ${renderDistribution(aiScores.audit.distribution)}`)
      lines.push(`Impact distribution: ${renderDistribution(aiScores.impact.distribution)}`)
      lines.push(`QOL distribution: ${renderDistribution(aiScores.qol.distribution)}`)
    }

    if (employerConcentration) {
      lines.push('')
      lines.push('EMPLOYER CONCENTRATION')
      lines.push(`Unique employers: ${employerConcentration.totalEmployers.toLocaleString()}`)
      for (const point of employerConcentration.curvePoints) {
        lines.push(
          `${point.employerPct.toFixed(1)}% employers (${point.employerCount.toLocaleString()}) -> ${point.jobsPct.toFixed(1)}% jobs (${point.jobCount.toLocaleString()})`,
        )
      }
      if (topEmployerSummary.length > 0) {
        lines.push('')
        lines.push('Top employers by job volume (first 10):')
        for (const employer of topEmployerSummary) {
          lines.push(
            `${employer.rank}. ${employer.companyName}: ${employer.jobCount.toLocaleString()} jobs (${employer.jobPct.toFixed(2)}%), cumulative ${employer.cumulativeJobsPct.toFixed(2)}%`,
          )
        }
      }
    }

    return lines.join('\n')
  }, [
    aiCompanyReviewsCount,
    aiScores,
    aiSummaryLength,
    cacheLoadSources,
    cacheIo,
    cacheIoRows,
    cacheDatabaseSchema,
    cacheDatabaseSchemaTables,
    globalDebugCoverage,
    scrapeLoad,
    sourceBreakdown,
    missingDescriptionSources,
    sourceLoadSources,
    scraperUrlTraversal,
    topEmployerSummary,
    totalJobsInDb,
    urlCache,
    employerConcentration,
  ])
  useEffect(() => {
    const timerId = window.setInterval(() => {
      setClockTick((value) => value + 1)
    }, 60_000)

    return () => window.clearInterval(timerId)
  }, [])

  useEffect(() => {
    if (!isDebugTextPopoverOpen) {
      return
    }

    window.setTimeout(() => {
      debugTextAreaRef.current?.focus()
      debugTextAreaRef.current?.select()
    }, 0)
  }, [isDebugTextPopoverOpen])

  const handleOpenDebugTextPopover = () => {
    setDebugTextCopyStatus('')
    setIsDebugTextPopoverOpen(true)
  }

  const handleCopyDebugText = async () => {
    if (!debugStatsText) {
      return
    }

    try {
      await navigator.clipboard.writeText(debugStatsText)
      setDebugTextCopyStatus('Copied to clipboard.')
    } catch {
      debugTextAreaRef.current?.focus()
      debugTextAreaRef.current?.select()
      setDebugTextCopyStatus('Clipboard blocked. Press Cmd+C to copy.')
    }
  }

  const renderJobTile = (wrapper: any, variant: 'card' | 'hero') => (
    <JobTile
      key={wrapper.job?.name + wrapper.job?.location + wrapper.job?.company_name + wrapper.job?.source_url + matchedResumeText + variant}
      variant={variant}
      wrapper={wrapper}
      isHiddenJob={isHiddenWrapper(wrapper)}
      isHiddenCompany={Boolean(normalizeCompanyName(wrapper.job?.company_name) && hiddenCompanies.includes(normalizeCompanyName(wrapper.job?.company_name)))}
      isUserCreatedJob={Boolean(wrapper.job?.source_url && addedJobSourceUrls.has(String(wrapper.job.source_url).trim()))}
      resumeText={matchedResumeText}
      resumeDisplayName={uploadedResumeName}
      selectedResumeIds={selectedResumeIds}
      resumeCatalogById={resumeCatalogById}
      onAuditRequest={auditEnabled ? handleAuditRequest : undefined}
      onRerollAiRequest={searchDebugEnabled ? handleRerollAiRequest : undefined}
      auditResultOverride={wrapper.job?.source_url ? auditResults[wrapper.job.source_url] : undefined}
      impactResultOverride={wrapper.job?.source_url ? impactResults[wrapper.job.source_url] : undefined}
      locationText={locationText}
      scoreWeights={scoreWeights}
      qualityOfLifeResultOverride={wrapper.job?.source_url ? qualityOfLifeResults[wrapper.job.source_url] : undefined}
      onHideJob={handleHideJob}
      onHideCompany={handleHideCompany}
      onShowJob={handleShowJob}
      onShowCompany={handleShowCompany}
      isHighlighted={Boolean(wrapper.job?.source_url && savedJobIds.includes(String(wrapper.job.source_url).trim()))}
      onToggleHighlightJob={handleToggleHighlightJob}
      jobUserNote={wrapper.job?.source_url ? userNotesByJob[wrapper.job.source_url] : undefined}
      companyUserNote={normalizeCompanyName(wrapper.job?.company_name) ? userNotesByCompany[normalizeCompanyName(wrapper.job?.company_name)] : undefined}
      companyTagColors={normalizeCompanyName(wrapper.job?.company_name) ? companyColorTagsByCompany[normalizeCompanyName(wrapper.job?.company_name)] : undefined}
      onSaveUserNote={wrapper.job?.source_url ? (note) => handleSaveUserNote(wrapper.job!.source_url!, note) : undefined}
      onClearUserNote={wrapper.job?.source_url ? () => handleClearUserNote(wrapper.job!.source_url!) : undefined}
      onSaveCompanyUserNote={normalizeCompanyName(wrapper.job?.company_name) ? (note) => handleSaveCompanyNote(wrapper.job!.company_name!, note) : undefined}
      onClearCompanyUserNote={normalizeCompanyName(wrapper.job?.company_name) ? () => handleClearCompanyNote(wrapper.job!.company_name!) : undefined}
      onSetCompanyTagColors={normalizeCompanyName(wrapper.job?.company_name) ? (colors) => handleSetCompanyColorTags(wrapper.job!.company_name!, colors) : undefined}
      onAwardReadCompletion={wrapper.job?.source_url ? () => handleAwardReadCompletion(wrapper.job!.source_url) : undefined}
      hasReadCompletionAwarded={Boolean(wrapper.job?.source_url && readBonusAwardedJobUrls.includes(wrapper.job.source_url))}
      onSaveUserCreatedJobDetails={handleSaveUserCreatedJobDetails}
      jobStatusRecord={wrapper.job?.company_name ? jobStatusesByCompany[String(wrapper.job.company_name).trim().toLowerCase()] : undefined}
      onSetJobStatus={wrapper.job?.company_name ? (nextStatus) => handleSetJobStatus(wrapper.job!.company_name, nextStatus) : undefined}
      searchDebugEnabled={searchDebugEnabled}
    />
  )

  const suggestedJobTitles = useMemo(() => {
    const seen = new Set<string>()
    const roleFamilies = new Set<string>()
    const diverseTitles: string[] = []
    const fallbackTitles: string[] = []
    const getRoleFamily = (title: string): string => {
      const normalized = title.toLowerCase()
      if (/engineer|developer|software|technical|technology|data|machine learning|\bai\b/.test(normalized)) return 'technology'
      if (/health|medical|clinical|nurse|doctor|care|pharma/.test(normalized)) return 'health'
      if (/research|scientist|science|laboratory|lab\b/.test(normalized)) return 'science'
      if (/teacher|education|learning|training|student|academic/.test(normalized)) return 'education'
      if (/policy|legal|counsel|advocacy|government|human rights/.test(normalized)) return 'policy'
      if (/finance|account|investment|fundraising|grant/.test(normalized)) return 'finance'
      if (/marketing|communications|content|writer|community|partnership/.test(normalized)) return 'communications'
      if (/operations|program|project|product|people|human resources|recruit/.test(normalized)) return 'operations'
      return 'other'
    }
    for (const wrapper of jobs) {
      const title = String(wrapper?.job?.name ?? '').trim()
      if (!title || seen.has(title)) {
        continue
      }
      seen.add(title)
      const roleFamily = getRoleFamily(title)
      if (!roleFamilies.has(roleFamily)) {
        roleFamilies.add(roleFamily)
        diverseTitles.push(title)
      } else {
        fallbackTitles.push(title)
      }
    }
    return [...diverseTitles, ...fallbackTitles].slice(0, 6)
  }, [jobs])

  const isFirstPage = currentPage === 1
  const shouldShowHeroJob = activeRoute === 'jobs'
  const heroJob = shouldShowHeroJob && isFirstPage && visibleJobs.length > 0 ? visibleJobs[0] : null
  const gridJobs = heroJob ? visibleJobs.slice(1) : visibleJobs
  const userScoredJobsCount = interactedJobList.filter(hasUserScore).length
  const savedJobsCount = savedJobs.length
  const savedEmployerNames = new Set(savedEmployers.map((wrapper) => wrapper.employer.name))
  const hiddenItemsCount = interactedJobList.filter(isHiddenWrapper).length
  const availableTagColors = Array.from(new Set(Object.values(companyColorTagsByCompany).flat()))
  const hasResumeForHint = Boolean(resumeText.trim() || uploadedResumeName.trim())
  const hasLocationForHint = Boolean(locationText.trim())
  const hasDismissedSetupPrompts = dismissedSetupBanners.resume && dismissedSetupBanners.location
  const shouldShowRefineSearchHint = activeRoute === 'jobs'
    && !activeSearchText.trim()
    && !prioritizedEmployerImpactCategory
    && (hasResumeForHint && hasLocationForHint || hasDismissedSetupPrompts)
    && !isRefineSearchHintDismissed

  // Every search modifier that's on, as a removable chip in the search bar (the owner's ask, 2026-10-10: "Show all applied
  // search modifiers in the search bar (weights, tags, seniority, agency)"): those the current search uses, as the sidebar shows them.
  const usesEmployerWeights = activeRoute === 'companies' && !activeCompanyName
  const weightKeys: Array<keyof ScoreWeights> = usesEmployerWeights ? ['impact', 'location', 'audit', 'qualityOfLife', 'salary'] : SLIDERS.map((slider) => slider.key)
  // One changed weight is a tag named as its score with its multiple; two or more are one "Weights" tag (the owner,
  // 2026-10-17). Every tag opens its settings when clicked (ModifierPopover.tsx).
  const changedWeightTags = weightTags(scoreWeights, weightKeys)
  const hasResumeForWeights = uploadedResumeName.trim().length > 0 && matchedResumeText.trim().length > 0
  const weightSliders = () => (
    <ScoreWeightSliders
      weights={scoreWeights}
      onChange={setScoreWeights}
      hasResume={hasResumeForWeights}
      hasLocation={locationText.trim().length > 0}
      mode={usesEmployerWeights ? 'employers' : 'jobs'}
      inBubble
    />
  )
  const workArrangement = workArrangementLabel(includeRemoteJobs, includeInPersonJobs, includeHybridJobs)
  const hiddenTagColors = hideTagColors.filter((color) => availableTagColors.includes(color))
  const searchModifiers: SearchModifier[] = [
    {
      key: 'work', icon: 'business_center', label: workArrangement || 'All arrangements', active: Boolean(workArrangement),
      title: `Work arrangement: ${[includeRemoteJobs && 'remote', includeInPersonJobs && 'in person', includeHybridJobs && 'hybrid'].filter(Boolean).join(', ')}`,
      removeLabel: 'Show every work arrangement',
      onRemove: () => {
        setIncludeRemoteJobs(true)
        setIncludeInPersonJobs(true)
        setIncludeHybridJobs(true)
      },
      editor: (
        <div className="modifier-checks">
          {([['Remote', includeRemoteJobs, handleIncludeRemoteJobsChange], ['In person', includeInPersonJobs, handleIncludeInPersonJobsChange], ['Hybrid', includeHybridJobs, handleIncludeHybridJobsChange]] as const).map(([label, checked, onToggle]) => (
            <label key={label} className={`modifier-choice${checked ? ' modifier-choice--on' : ''}`}>
              <input type="checkbox" checked={checked} onChange={(event) => onToggle(event.target.checked)} />
              <span>{label}</span>
            </label>
          ))}
        </div>
      ),
      editorWidth: 240,
    },
    // One key for the weights tag, single or several, so its open settings stay open as weights change.
    // At the defaults, a Weights entry that shows only while its settings are open.
    ...(changedWeightTags.length > 0 ? changedWeightTags : [{ id: 'weights', label: 'Prioritize', keys: [] as Array<keyof ScoreWeights>, level: undefined }]).map((tag) => ({
      key: 'weights',
      active: changedWeightTags.length > 0,
      label: tag.label,
      level: tag.level,
      icon: tag.level === undefined ? 'tune' : undefined,
      title: tag.keys.length === 0 ? 'Prioritize (nothing prioritized)' : tag.level === undefined
        ? `Prioritize: ${tag.keys.map((key) => `${SLIDERS.find((slider) => slider.key === key)?.label ?? key} ${Number(scoreWeights[key].toFixed(2))}x`).join(', ')}`
        : `${tag.label} priority`,
      removeLabel: tag.level === undefined ? 'Clear every priority' : `Set ${tag.label.toLowerCase()} back to its default`,
      onRemove: () => setScoreWeights({ ...scoreWeights, ...Object.fromEntries(tag.keys.map((key) => [key, DEFAULT_SCORE_WEIGHTS[key]])) }),
      // Every weight, whichever tag it is (the owner, 2026-10-17: "when it's a single weight ... it should show all the
      // weights when you click it").
      editor: weightSliders(),
      editorWidth: 400,
    })),
    {
      key: 'salaryBand', icon: 'payments', active: Boolean(salaryBand),
      label: salaryBand ? salaryBandLabel(salaryBand) : 'Any salary',
      title: 'Salary range (posted pay, else an estimate)', removeLabel: 'Remove the salary range', onRemove: () => setSalaryBand(null),
      editor: (
        <SalaryPanel
          key={`${scoreWeights.salary}|${salaryBand?.minUsd ?? ''}|${salaryBand?.maxUsd ?? ''}|${salaryModel}`}
          model={salaryModel}
          onModelChange={setSalaryModel}
          weight={scoreWeights.salary}
          onWeightChange={(salary) => setScoreWeights({ ...scoreWeights, salary })}
          band={salaryBand}
          onBandChange={setSalaryBand}
          hideReset
        />
      ),
      editorWidth: 380,
    },
    ...(!usesEmployerWeights ? [{
      key: 'seniority', icon: 'school', active: Boolean(seniority),
      label: seniority ? SENIORITY_OPTIONS.find((option) => option.value === seniority)?.label ?? seniority : 'Any seniority',
      title: 'Seniority filter', removeLabel: 'Remove the seniority filter', onRemove: () => setSeniority(null),
      editor: <ChoiceList name="search-seniority" options={[{ value: '', label: 'Any seniority' }, ...SENIORITY_OPTIONS]} value={seniority ?? ''} onChange={(value) => setSeniority(value || null)} />,
      editorWidth: 240,
    }] : []),
    ...(!usesEmployerWeights ? [{
      key: 'agency', icon: 'handshake', active: middlemanFilter !== 'include',
      label: middlemanFilter === 'only' ? 'Agencies only' : middlemanFilter === 'exclude' ? 'No agencies' : 'Agencies shown',
      title: `Staffing agencies and job boards: ${MIDDLEMAN_OPTIONS.find((option) => option.value === middlemanFilter)?.label ?? middlemanFilter}`,
      removeLabel: 'Show staffing agencies and job boards again', onRemove: () => setMiddlemanFilter('include'),
      editor: <ChoiceList name="search-agencies" options={MIDDLEMAN_OPTIONS} value={middlemanFilter} onChange={setMiddlemanFilter} />,
      editorWidth: 260,
    }] : []),
    // Hidden tags: one bubble, the colour's own when one is hidden, "N tags hidden" when several are (the owner, 2026-10-17:
    // "group all the tags when multiple are hidden"); its settings list every tag colour.
    ...(availableTagColors.length > 0 ? [{
      key: 'tags', icon: hiddenTagColors.length !== 1 ? 'label' : undefined, active: hiddenTagColors.length > 0,
      swatch: hiddenTagColors.length === 1 ? hiddenTagColors[0] : undefined,
      label: hiddenTagColors.length === 1 ? `${TAG_COLOR_LABELS[hiddenTagColors[0]]} tags hidden` : hiddenTagColors.length > 1 ? `${hiddenTagColors.length} tags hidden` : 'No tags hidden',
      title: hiddenTagColors.length > 0 ? `Hiding ${hiddenTagColors.map((color) => TAG_COLOR_LABELS[color].toLowerCase()).join(', ')}-tagged ${usesEmployerWeights ? 'employers' : 'jobs'}` : `Hide tagged ${usesEmployerWeights ? 'employers' : 'jobs'}`,
      removeLabel: `Show tagged ${usesEmployerWeights ? 'employers' : 'jobs'} again`,
      onRemove: () => setHideTagColors(hideTagColors.filter((value) => !availableTagColors.includes(value))),
      editor: (
        <div className="modifier-checks">
          {availableTagColors.map((color) => {
            const hidden = hideTagColors.includes(color)
            return (
              <label key={color} className={`modifier-choice${hidden ? ' modifier-choice--on' : ''}`}>
                <input
                  type="checkbox"
                  checked={hidden}
                  onChange={(event) => setHideTagColors(event.target.checked ? [...hideTagColors, color] : hideTagColors.filter((value) => value !== color))}
                />
                <span className={`sf-tag-filter-swatch sf-tag-filter-swatch--${color}`} aria-hidden="true" />
                <span>Hide {TAG_COLOR_LABELS[color].toLowerCase()} tags</span>
              </label>
            )
          })}
        </div>
      ),
      editorWidth: 240,
    }] : []),
  ]

  return (
    <div className="app-shell">
      <ScoredCoveragePopover />
      <Sidebar
        savedCount={savedJobsCount}
        savedEmployerCount={savedEmployers.length}
        userScoredCount={userScoredJobsCount}
        hiddenCount={hiddenItemsCount}
        activeRoute={activeRoute}
        isEmployerDetail={Boolean(activeCompanyName)}
        locationText={locationText}
        onSelectLocation={handleLocationSelect}
        uploadedResumeName={uploadedResumeName}
        resumeText={resumeText}
        isResumeLoading={isResumeLoading}
        query={activeSearchText}
        onResumeUpload={onResumeUpload}
        onRecalculate={() => setRecalculateNonce((value) => value + 1)}
        onResumeClear={onResumeClear}
        resumeMatchingEnabled={isResumeMatchingEnabled}
        onResumeMatchingChange={setIsResumeMatchingEnabled}
        includeRemoteJobs={includeRemoteJobs}
        includeInPersonJobs={includeInPersonJobs}
        includeHybridJobs={includeHybridJobs}
        onIncludeRemoteJobsChange={handleIncludeRemoteJobsChange}
        onIncludeInPersonJobsChange={handleIncludeInPersonJobsChange}
        onIncludeHybridJobsChange={handleIncludeHybridJobsChange}
        hasResume={Boolean(resumeText.trim() || uploadedResumeName.trim())}
        hasLocation={Boolean(locationText.trim())}
        seniority={seniority}
        onSeniorityChange={setSeniority}
        middlemen={middlemanFilter}
        onMiddlemenChange={setMiddlemanFilter}
        selectedCategory={prioritizedEmployerImpactCategory}
        onCategoryChange={setPrioritizedEmployerImpactCategory}
        scoreWeights={scoreWeights}
        onScoreWeightsChange={setScoreWeights}
        salaryBand={salaryBand}
        onSalaryBandChange={setSalaryBand}
        salaryModel={salaryModel}
        onSalaryModelChange={setSalaryModel}
        availableTagColors={availableTagColors}
        hideTagColors={hideTagColors}
        onHideTagColorsChange={setHideTagColors}
        searchDebugEnabled={searchDebugEnabled}
        promptVersions={promptVersions}
        selectedPromptVersion={selectedPromptVersion}
        onPromptVersionChange={setSelectedPromptVersion}
        totalJobs={totalJobsInDb}
        tagCloud={tagCloud}
        onTagCloudOpen={() => socket.emit('tagCloud:request')}
        onTagCloudWordClick={(word) => handleTextSearch(word)}
        onOpenSitePage={(page) => {
          setIsSidebarOpen(false)
          sitePage.open(page)
        }}
        isMobileOpen={isSidebarOpen}
        onMobileClose={() => setIsSidebarOpen(false)}
      />
      <SitePageOverlay page={sitePage.page} onClose={sitePage.close} onOpen={sitePage.open} />
      <ScoreMatrixOverlay route={scoreMatrix.route} onClose={scoreMatrix.close} onSwitch={scoreMatrix.switchScore} />

      <div className="app-main">
        <header className="topbar">
          <section
              className={`topbar__inner${!hasTextQuery && isJobsRoute ? ' topbar__inner--needs-text' : ''}`}
            aria-label="Primary search controls"
          >
            <a className="topbar__brand" href={mobileRouteHref('jobs')} aria-label="Open Source for Good: issues">
              <BrandLeaf />
            </a>
            {activeRoute === 'companies' && activeCompanyName && (
              // In the top bar (fixed), so it stays in reach while the employer's page scrolls; back one level (the owner, 2026-10-15).
              <button type="button" className="content__back topbar__back" onClick={handleEmployerBack} aria-label="Back">
                <Icon name="arrow_back" />
                <span className="topbar__back-label">Back</span>
              </button>
            )}
            <div
              className={`topbar__search${!hasTextQuery && isJobsRoute ? ' topbar__search--highlight' : ''}${!isSearchRoute ? ' topbar__search--disabled' : ''}`}
              title={isSearchRoute ? undefined : 'Search is unavailable in this view'}
            >
              <SearchTextEntry
                onSearch={handleTextSearch}
                onEmployerSelect={handleOpenEmployer}
                resultCount={isEmployerBrowseRoute ? employerTotalItems : totalItems}
                highlight={!hasTextQuery && isJobsRoute}
                initialQuery={activeSearchText}
                selectedCategory={prioritizedEmployerImpactCategory}
                onCategoryChange={setPrioritizedEmployerImpactCategory}
                modifiers={searchModifiers}
                suggestedJobTitles={suggestedJobTitles}
                totalJobsInDb={totalJobsInDb}
                isEnabled={isSearchRoute}
                resumeText={uploadedResumeName.trim().length > 0 ? matchedResumeText : ''}
                panelExtra={isJobsRoute ? (
                  <PriorityToggles
                    weights={scoreWeights}
                    onChange={setScoreWeights}
                    hasResume={uploadedResumeName.trim().length > 0 && matchedResumeText.trim().length > 0}
                    hasLocation={locationText.trim().length > 0}
                    onNeedResume={() => setIsResumePopoverOpen(true)}
                    onNeedLocation={() => setIsLocationPopoverOpen(true)}
                  />
                ) : undefined}
              />
              <LocationPopover
                locationText={locationText}
                onSelectLocation={handleLocationSelect}
                includeRemoteJobs={includeRemoteJobs}
                includeInPersonJobs={includeInPersonJobs}
                onIncludeRemoteJobsChange={handleIncludeRemoteJobsChange}
                onIncludeInPersonJobsChange={handleIncludeInPersonJobsChange}
                isOpen={isLocationPopoverOpen}
                onOpenChange={setIsLocationPopoverOpen}
                isEnabled={isSearchRoute}
              />
              {shouldShowRefineSearchHint && (
                <div className="topbar-refine-hint" role="status">
                  <span>Refine your search for roles, companies, and skills</span>
                  <button
                    type="button"
                    className="topbar-refine-hint__dismiss"
                    onClick={() => {
                      window.localStorage.setItem(REFINE_SEARCH_HINT_DISMISSED_KEY, 'true')
                      setIsRefineSearchHintDismissed(true)
                    }}
                    aria-label="Dismiss search refinement hint"
                  >
                    <Icon name="close" />
                  </button>
                </div>
              )}
            </div>

            <ResumePopover
              uploadedResumeName={uploadedResumeName}
              resumeText={resumeText}
              isResumeLoading={isResumeLoading}
              query={activeSearchText}
              onResumeUpload={onResumeUpload}
              onRecalculate={() => setRecalculateNonce((value) => value + 1)}
              onResumeClear={onResumeClear}
              matchingEnabled={isResumeMatchingEnabled}
              onMatchingChange={setIsResumeMatchingEnabled}
              isOpen={isResumePopoverOpen}
              onOpenChange={setIsResumePopoverOpen}
              isEnabled={isJobsRoute || activeRoute === 'companies'}
            />
            <div className="topbar-actions-menu" ref={topbarActionsMenuRef}>
              <button
                type="button"
                className={`topbar-actions-menu__trigger${isActionsMenuOpen ? ' topbar-actions-menu__trigger--open' : ''}`}
                onClick={() => setIsActionsMenuOpen((open) => !open)}
                aria-label="Open actions menu"
                aria-expanded={isActionsMenuOpen}
                aria-haspopup="menu"
              >
                <Icon name="menu" />
              </button>
              <ActionsMenu
                visiblePopover={isActionsMenuOpen ? 'actions' : null}
                setHoverPopover={() => setIsActionsMenuOpen(true)}
                panelRef={actionsPanelRef}
                panelStyle={{}}
                onExportAllData={handleExportAllData}
                onExportPageAsCsv={handleExportPageAsCsv}
                onImportAllData={handleImportAllData}
                hiddenCount={hiddenItemsCount}
                showHiddenJobs={showHiddenJobs}
                onShowHiddenJobsChange={setShowHiddenJobs}
                showClosedJobs={showClosedJobs}
                onShowClosedJobsChange={setShowClosedJobs}
                isTrackerOpen={isTrackerOpen}
                onToggleTracker={() => { setIsTrackerOpen((open) => !open); setIsActionsMenuOpen(false) }}
                isEnabled={hasVisibleResults}
              />
            </div>
          </section>
        </header>

        <main className="content" id="jobs">
          <nav className="mobile-bar" aria-label="Sections">
            <a className={`mobile-bar__link${activeRoute === 'jobs' ? ' mobile-bar__link--active' : ''}`} href={mobileRouteHref('jobs')}>
              <Icon name="explore" />
              Jobs
            </a>
            <a className={`mobile-bar__link${activeRoute === 'companies' ? ' mobile-bar__link--active' : ''}`} href={mobileRouteHref('companies')}>
              <Icon name="domain" />
              Employers
            </a>
            {savedJobsCount > 0 && (
              <a className={`mobile-bar__link${activeRoute === 'saved' ? ' mobile-bar__link--active' : ''}`} href={mobileRouteHref('saved')}>
                <Icon name="bookmark_border" />
                Saved
              </a>
            )}
            <button type="button" className="mobile-bar__filters" onClick={() => setIsSidebarOpen(true)} aria-expanded={isSidebarOpen}>
              <Icon name="tune" />
              Filters
            </button>
          </nav>
          <div className="content__heading">
            <h1 className="content__title">
              {activeRoute === 'companies' && <Icon name="domain" />}
              {activeCompanyName ?? ROUTE_TITLES[activeRoute]}
              {isEmployerBrowseRoute && (
                <span className="content__count">{employerTotalItems.toLocaleString()} employers</span>
              )}
            </h1>

          </div>

          {activeRoute === 'jobs' && (
            <DiscoverSetupBanners
              hasResume={uploadedResumeName.trim().length > 0 && resumeText.trim().length > 0}
              hasLocation={locationText.trim().length > 0}
              totalJobsInDb={totalJobsInDb}
              onOpenResume={() => setIsResumePopoverOpen(true)}
              onOpenLocation={() => setIsLocationPopoverOpen(true)}
              onDismissedChange={setDismissedSetupBanners}
            />
          )}

          <div className="legacy-scope app">
      {searchDebugEnabled && globalDebugCoverage && totalJobsInDb > 0 && (
        <details className="app-debug-pane">
          <summary className="app-debug-pane__summary">
            <span className="app-debug-pane__summary-title">Debug stats</span>
            <span className="app-debug-pane__summary-meta">
              {sourceBreakdown.length.toLocaleString()} sources · audit {globalDebugCoverage.withAuditScorePct.toFixed(1)}% jobs / {globalDebugCoverage.withAuditCompanyPct.toFixed(1)}% companies · impact {globalDebugCoverage.withImpactScorePct.toFixed(1)}% jobs / {globalDebugCoverage.withImpactCompanyPct.toFixed(1)}% companies · qol {globalDebugCoverage.withQolScorePct.toFixed(1)}% jobs / {globalDebugCoverage.withQolCompanyPct.toFixed(1)}% companies · badge-eligible {globalDebugCoverage.eligibleForBadgePct.toFixed(1)}% jobs / {globalDebugCoverage.eligibleForBadgeCompanyPct.toFixed(1)}% companies · classification {globalDebugCoverage.withClassificationPct.toFixed(1)}% of eligible jobs / {globalDebugCoverage.withClassificationCompanyPct.toFixed(1)}% of eligible companies · missing descriptions {globalDebugCoverage.missingDescriptionPct.toFixed(1)}% · geocoded {globalDebugCoverage.geocodedPct.toFixed(1)}%
            </span>
          </summary>
          <div className="app-debug-pane__content">
            {debugStatsText && (
              <div className="app-debug-pane__actions">
                <button type="button" className="app-debug-pane__export-btn" onClick={handleOpenDebugTextPopover}>
                  Open debug text
                </button>
              </div>
            )}
            <p className="app-debug-counts">
              audit {globalDebugCoverage.withAuditScoreCount.toLocaleString()} ({globalDebugCoverage.withAuditScorePct.toFixed(1)}%) ·
              impact {globalDebugCoverage.withImpactScoreCount.toLocaleString()} ({globalDebugCoverage.withImpactScorePct.toFixed(1)}%) ·
              qol {globalDebugCoverage.withQolScoreCount.toLocaleString()} ({globalDebugCoverage.withQolScorePct.toFixed(1)}%) ·
              badge-eligible {globalDebugCoverage.eligibleForBadgeCount.toLocaleString()} ({globalDebugCoverage.eligibleForBadgePct.toFixed(1)}%) ·
              classification {globalDebugCoverage.withClassificationCount.toLocaleString()} ({globalDebugCoverage.withClassificationPct.toFixed(1)}% of eligible) ·
              missing descriptions {globalDebugCoverage.missingDescriptionCount.toLocaleString()} ({globalDebugCoverage.missingDescriptionPct.toFixed(1)}%) ·
              geocoded {globalDebugCoverage.geocodedCount.toLocaleString()} ({globalDebugCoverage.geocodedPct.toFixed(1)}%)
            </p>
            {scrapeLoad && (
              <p className="app-debug-counts app-debug-counts--secondary">
                job load cache {scrapeLoad.jobsFromCacheCount.toLocaleString()} ({scrapeLoad.jobsFromCachePct.toFixed(1)}%) · source {scrapeLoad.jobsFromSourceCount.toLocaleString()} ({scrapeLoad.jobsFromSourcePct.toFixed(1)}%)
                {urlCache && urlCache.totalLookups > 0 && (
                  <> · url cache hits {urlCache.hits.toLocaleString()} ({urlCache.hitPct.toFixed(1)}%) · misses {urlCache.misses.toLocaleString()} ({urlCache.missPct.toFixed(1)}%) · total lookups {urlCache.totalLookups.toLocaleString()}</>
                )}
              </p>
            )}
            {sourceStatsRows.length > 0 && (
              <div className="app-debug-sources app-debug-source-stats">
                <p className="app-debug-counts app-debug-counts--secondary app-debug-sources__title">
                  per-source stats · {sourceStatsRows.length.toLocaleString()} sources · click a column to sort
                </p>
                <div className="app-debug-cache-io__table-wrap app-debug-source-stats__table-wrap">
                  <table className="app-debug-cache-io__table app-debug-source-stats__table">
                    <thead>
                      <tr>
                        <th scope="col">Source</th>
                        {renderSourceStatsSortHeader('totalCount', 'Jobs')}
                        {renderSourceStatsSortHeader('missingDescCount', 'Missing desc')}
                        {renderSourceStatsSortHeader('cacheLoadCount', 'Loaded: cache')}
                        {renderSourceStatsSortHeader('freshLoadCount', 'Loaded: fresh')}
                        {renderSourceStatsSortHeader('urlHitCount', 'URL cache hits')}
                        {renderSourceStatsSortHeader('urlMissCount', 'URL cache misses')}
                        {renderSourceStatsSortHeader('traversalActual', 'URLs visited')}
                        {renderSourceStatsSortHeader('traversalPlanned', 'URLs planned')}
                        <th scope="col">Traversal stop reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sortedSourceStatsRows.map((row) => (
                        <tr key={row.label}>
                          <td><strong>{row.label}</strong></td>
                          <td>{row.totalCount === null ? '—' : `${row.totalCount.toLocaleString()} (${row.totalPct?.toFixed(1)}%)`}</td>
                          <td>{row.missingDescCount === null ? '—' : `${row.missingDescCount.toLocaleString()} (${row.missingDescPct?.toFixed(1)}%)`}</td>
                          <td>{row.cacheLoadCount === null ? '—' : `${row.cacheLoadCount.toLocaleString()} (${row.cacheLoadPct?.toFixed(1)}%)`}</td>
                          <td>{row.freshLoadCount === null ? '—' : `${row.freshLoadCount.toLocaleString()} (${row.freshLoadPct?.toFixed(1)}%)`}</td>
                          <td>{row.urlHitCount === null ? '—' : `${row.urlHitCount.toLocaleString()} (${row.urlHitPct?.toFixed(1)}%)`}</td>
                          <td>{row.urlMissCount === null ? '—' : `${row.urlMissCount.toLocaleString()} (${row.urlMissPct?.toFixed(1)}%)`}</td>
                          <td>{row.traversalActual === null ? '—' : row.traversalActual.toLocaleString()}</td>
                          <td>{row.traversalPlanned === null ? 'unknown' : row.traversalPlanned.toLocaleString()}</td>
                          <td>{row.traversalStopReason || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            {cacheIo && cacheIoRows.length > 0 && (
              <div className="app-debug-sources app-debug-cache-io">
                <p className="app-debug-counts app-debug-counts--secondary app-debug-sources__title">
                  cache/database reads {cacheIo.totalReadOps.toLocaleString()} (cache {cacheIo.totalCacheReadOps.toLocaleString()} · db {cacheIo.totalDatabaseReadOps.toLocaleString()}) · writes {cacheIo.totalWriteOps.toLocaleString()}
                </p>
                <div className="app-debug-cache-io__table-wrap">
                  <table className="app-debug-cache-io__table">
                    <thead>
                      <tr>
                        <th scope="col">Path</th>
                        <th scope="col">Kind</th>
                        <th scope="col">Backend</th>
                        <th scope="col">DB source file</th>
                        <th scope="col">Reads</th>
                        <th scope="col">Hits</th>
                        <th scope="col">Misses</th>
                        <th scope="col">Writes</th>
                        <th scope="col">Hybrid flow</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cacheIoRows.map((row) => (
                        <tr key={`${row.kind}-${row.path}`}>
                          <td>{row.path}</td>
                          <td>{row.kind}</td>
                          <td>{row.backend}</td>
                          <td>{row.dbSourceFile || 'n/a'}</td>
                          <td>{row.readOps.toLocaleString()}</td>
                          <td>{row.readHits.toLocaleString()}</td>
                          <td>{row.readMisses.toLocaleString()}</td>
                          <td>{row.writeOps.toLocaleString()}</td>
                          <td>
                            db hit {row.hybridFlow.dbReadHits.toLocaleString()} · db miss {row.hybridFlow.dbReadMisses.toLocaleString()} · json fallback {row.hybridFlow.legacyReadHits.toLocaleString()} · hydrate to db {row.hybridFlow.dbHydrateWrites.toLocaleString()} · direct db write {row.hybridFlow.dbDirectWrites.toLocaleString()}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            {cacheDatabaseSchema && cacheDatabaseSchemaTables.length > 0 && (
              <div className="app-debug-sources app-debug-cache-schema">
                <p className="app-debug-counts app-debug-counts--secondary app-debug-sources__title">
                  cache database schema ({cacheDatabaseSchema.databaseFile})
                </p>
                <div className="app-debug-cache-io__table-wrap">
                  <table className="app-debug-cache-io__table app-debug-cache-schema__table">
                    <thead>
                      <tr>
                        <th scope="col">Table</th>
                        <th scope="col">Type</th>
                        <th scope="col">Rows</th>
                        <th scope="col">Columns</th>
                        <th scope="col">Keys</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cacheDatabaseSchemaTables.map((table) => (
                        <tr key={table.name}>
                          <td>{table.name}</td>
                          <td>{table.tableType}</td>
                          <td>{table.rowCount === null ? 'n/a' : table.rowCount.toLocaleString()}</td>
                          <td>
                            <div className="app-debug-cache-schema__cell-list">
                              {table.columns.map((column) => (
                                <div key={`${table.name}-col-${column.name}`} className="app-debug-cache-schema__line">
                                  {formatSchemaColumn(column)}
                                </div>
                              ))}
                            </div>
                          </td>
                          <td>
                            <div className="app-debug-cache-schema__cell-list">
                              {table.keys.length === 0 && (
                                <div className="app-debug-cache-schema__line">n/a</div>
                              )}
                              {table.keys.map((key) => (
                                <div key={`${table.name}-key-${key.name}`} className="app-debug-cache-schema__line">
                                  {formatSchemaKey(key)}
                                </div>
                              ))}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            {debugStatusSummary && (
              <p className="app-debug-counts app-debug-counts--secondary">
                debug {debugStatusSummary}
              </p>
            )}
            {aiSummaryLength && (
              <p className="app-debug-counts app-debug-counts--secondary">
                AI coverage from {aiCompanyReviewsCount.toLocaleString()} company reviews · summary avg overall {aiSummaryLength.overallAvgWords.toFixed(1)} words / {aiSummaryLength.overallAvgChars.toFixed(1)} chars
                {' '}| audit {aiSummaryLength.auditAvgWords.toFixed(1)}w / {aiSummaryLength.auditAvgChars.toFixed(1)}c
                {' '}· impact {aiSummaryLength.impactAvgWords.toFixed(1)}w / {aiSummaryLength.impactAvgChars.toFixed(1)}c
                {' '}· qol {aiSummaryLength.qolAvgWords.toFixed(1)}w / {aiSummaryLength.qolAvgChars.toFixed(1)}c
              </p>
            )}
            {aiScores && (
              <p className="app-debug-counts app-debug-counts--secondary">
                avg score audit {aiScores.audit.avg.toFixed(1)} · impact {aiScores.impact.avg.toFixed(1)} · qol {aiScores.qol.avg.toFixed(1)}
                {' '}| dist audit [{renderDistribution(aiScores.audit.distribution)}]
                {' '}| impact [{renderDistribution(aiScores.impact.distribution)}]
                {' '}| qol [{renderDistribution(aiScores.qol.distribution)}]
              </p>
            )}
            {employerConcentration && employerCurvePoints.length > 0 && (
              <div className="app-debug-employers">
                <p className="app-debug-counts app-debug-counts--secondary app-debug-sources__title">
                  employer concentration · {employerConcentration.totalEmployers.toLocaleString()} unique employers · {employerConcentration.totalJobs.toLocaleString()} total jobs
                </p>
                <div className="app-debug-employers__graph-wrap">
                  <svg
                    className="app-debug-employers__graph"
                    viewBox="0 0 100 100"
                    preserveAspectRatio="none"
                    role="img"
                    aria-label="Percent of employers versus percent of jobs coverage"
                  >
                    <polyline
                      points="0,100 100,0"
                      className="app-debug-employers__line app-debug-employers__line--baseline"
                    />
                    <polyline
                      points={employerCurvePoints.map((point) => `${point.employerPct.toFixed(2)},${(100 - point.jobsPct).toFixed(2)}`).join(' ')}
                      className="app-debug-employers__line app-debug-employers__line--actual"
                    />
                  </svg>
                </div>
                <div className="app-debug-sources__list app-debug-employers__checkpoints">
                  {employerCurvePoints.map((point) => (
                    <span key={`curve-${point.employerPct}`} className="app-debug-sources__item app-debug-employers__point">
                      <strong>{point.employerPct.toFixed(0)}%</strong> employers ({point.employerCount.toLocaleString()}) {'->'} {point.jobsPct.toFixed(1)}% jobs ({point.jobCount.toLocaleString()})
                    </span>
                  ))}
                </div>
                {topEmployers.length > 0 && (
                  <details className="app-debug-employers__top-list">
                    <summary className="app-debug-employers__top-list-summary">
                      Top {topEmployers.length.toLocaleString()} employers by job volume
                    </summary>
                    <div className="app-debug-employers__table-wrap">
                      <table className="app-debug-employers__table">
                        <thead>
                          <tr>
                            <th scope="col">#</th>
                            <th scope="col">Employer</th>
                            <th scope="col">Issues</th>
                            <th scope="col">Share</th>
                            <th scope="col">Cumulative</th>
                          </tr>
                        </thead>
                        <tbody>
                          {topEmployers.map((employer) => (
                            <tr key={`${employer.rank}-${employer.companyName}`}>
                              <td>{employer.rank}</td>
                              <td>{employer.companyName}</td>
                              <td>{employer.jobCount.toLocaleString()}</td>
                              <td>{employer.jobPct.toFixed(2)}%</td>
                              <td>{employer.cumulativeJobsPct.toFixed(2)}%</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                )}
              </div>
            )}
          </div>
        </details>
      )}
          </div>
      <ReportDialogHost />
      <SalaryAgreementHost />
      <GenericPopover
        isOpen={isDebugTextPopoverOpen}
        onClose={() => setIsDebugTextPopoverOpen(false)}
        title="Debug text export"
        className="app-debug-text-popover"
        headerActions={(
          <>
            {debugTextCopyStatus && <span className="app-debug-text-popover__status">{debugTextCopyStatus}</span>}
            <button type="button" className="app-debug-text-popover__copy" onClick={handleCopyDebugText}>
              Copy all
            </button>
          </>
        )}
      >
        <textarea
          ref={debugTextAreaRef}
          className="app-debug-text-popover__textarea"
          value={debugStatsText}
          readOnly
          spellCheck={false}
          aria-label="Condensed debug text"
        />
      </GenericPopover>
      <GlobalAIButton
        resumeText={resumeText}
        jobs={jobs}
        auditResults={auditResults}
        impactResults={impactResults}
        showButton={false}
        openSignal={openAiCorpusSignal}
      />
      <BulkAuditButton showButton={false} />


          <SearchLoadingBar
            isVisible={activeRoute === 'companies' ? isEmployerSearching : activeRoute !== 'saved-employers' && isSearching}
            hasSearchLocation={Boolean(locationText.trim())}
            hasSearchResume={Boolean(resumeText.trim() || uploadedResumeName)}
            candidateCount={totalItems}
          />

          {!(activeRoute === 'companies' ? isEmployerSearching : activeRoute !== 'saved-employers' && isSearching) && (
            <>
          {activeRoute !== 'companies' && searchDebugInfo !== null && (() => {
            const exc = searchDebugInfo.exclusions
            const t = searchDebugInfo.timings
            return (
              <div className="search-debug-panel" aria-label="Search debug info">
                <span className="search-debug-panel__badge">DEBUG</span>
                {searchDebugInfo.cacheHit && (
                  <span className="search-debug-panel__badge search-debug-panel__badge--cached">⚡ CACHED</span>
                )}
                <span className="search-debug-panel__item">
                  user: {searchDebugInfo.userLat !== null ? `lat ${searchDebugInfo.userLat.toFixed(4)}` : 'lat —'}{', '}
                  {searchDebugInfo.userLon !== null ? `lon ${searchDebugInfo.userLon.toFixed(4)}` : 'lon —'}
                </span>
                <span className="search-debug-panel__sep">|</span>
                <span className="search-debug-panel__item">query: &quot;{searchDebugInfo.query}&quot;</span>
                <span className="search-debug-panel__sep">|</span>
                <span className="search-debug-panel__item">location: &quot;{searchDebugInfo.locationText || '—'}&quot;</span>
                <span className="search-debug-panel__sep">|</span>
                <span className="search-debug-panel__item">input: {searchDebugInfo.totalJobsInput}</span>
                <span className="search-debug-panel__sep">|</span>
                <span className="search-debug-panel__item">visible: {searchDebugInfo.totalJobsVisible}</span>
                <span className="search-debug-panel__sep">|</span>
                <span className="search-debug-panel__item">matched: {searchDebugInfo.totalJobsMatched}</span>
                {t && (
                  <>
                    <span className="search-debug-panel__sep search-debug-panel__sep--section">/</span>
                    <span className="search-debug-panel__section-label">timings (ms):</span>
                    <span className="search-debug-panel__timing" title="Hidden/remote/rating filters">filter: {t.filterMs}</span>
                    <span className="search-debug-panel__timing" title="Text query matching">query: {t.queryMatchMs}</span>
                    <span className="search-debug-panel__timing" title="Geocoding user location">user-geo: {t.userGeocodeMs}</span>
                    <span className="search-debug-panel__timing" title={`Geocoding job locations — had coords: ${t.jobGeoHadCoords}, newly geocoded: ${t.jobGeoNewlyGeocoded}, skipped: ${t.jobGeoSkipped}`}>job-geo: {t.jobGeocodeMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--geo-detail" title="Jobs that already had valid coordinates">geo-had: {t.jobGeoHadCoords}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--geo-detail" title="Jobs that were newly geocoded this search">geo-new: {t.jobGeoNewlyGeocoded}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--geo-detail" title="Jobs skipped for geocoding (remote / no location / no user coords)">geo-skip: {t.jobGeoSkipped}</span>
                    <span className="search-debug-panel__timing" title="Total time scoring all jobs (excludes sort)">score: {t.scoreTotalMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--score-detail" title="Resume match scoring">s-resume: {t.scoreResumeMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--score-detail" title="Location/distance scoring">s-loc: {t.scoreLocationMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--score-detail" title="Freshness scoring">s-fresh: {t.scoreFreshnessMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--score-detail" title="Audit scoring">s-audit: {t.scoreAuditMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--score-detail" title="Quality of life scoring">s-qol: {t.scoreQolMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--score-detail" title="Impact scoring">s-impact: {t.scoreImpactMs}</span>
                    <span className="search-debug-panel__timing" title="Sorting scored jobs by total score">score-sort: {t.scoreSortMs}</span>
                    <span className="search-debug-panel__timing" title="Re-sort by user ratings">rating-sort: {t.userRatingSortMs}</span>
                    <span className="search-debug-panel__timing search-debug-panel__timing--total" title="Total search time">total: {t.totalMs}</span>
                  </>
                )}
                {exc && (
                  <>
                    <span className="search-debug-panel__sep search-debug-panel__sep--section">/</span>
                    <span className="search-debug-panel__section-label">excluded:</span>
                    {exc.hiddenByUrl > 0 && (
                      <span className="search-debug-panel__exclusion" title="Removed: job URL is in your hidden list">
                        hidden-url: {exc.hiddenByUrl}
                      </span>
                    )}
                    {exc.hiddenByCompany > 0 && (
                      <span className="search-debug-panel__exclusion" title="Removed: company is in your hidden list">
                        hidden-co: {exc.hiddenByCompany}
                      </span>
                    )}
                    {exc.remoteJobsFiltered > 0 && (
                      <span className="search-debug-panel__exclusion" title="Removed: include-remote-jobs is off">
                        remote-off: {exc.remoteJobsFiltered}
                      </span>
                    )}
                    {exc.userRatingFiltered > 0 && (
                      <span className="search-debug-panel__exclusion" title={`Removed by user-rating mode: ${exc.userRatingFilterMode}`}>
                        rating ({exc.userRatingFilterMode}): {exc.userRatingFiltered}
                      </span>
                    )}
                    {(exc.promptVersionFiltered ?? 0) > 0 && (
                      <span className="search-debug-panel__exclusion" title="Removed by prompt-version filter">
                        prompt-version: {exc.promptVersionFiltered ?? 0}
                      </span>
                    )}
                    {exc.queryMismatch > 0 && (
                      <span className="search-debug-panel__exclusion" title="Removed: text did not match query terms">
                        query-miss: {exc.queryMismatch}
                      </span>
                    )}
                    {exc.hiddenByUrl === 0 && exc.hiddenByCompany === 0 && exc.remoteJobsFiltered === 0 && exc.userRatingFiltered === 0 && (exc.promptVersionFiltered ?? 0) === 0 && exc.queryMismatch === 0 && (
                      <span className="search-debug-panel__item">none</span>
                    )}
                  </>
                )}
              </div>
            )
          })()}

              {activeRoute === 'companies' && activeCompanyName && activeEmployer && (
                <section className="hero-job" aria-label={`${activeEmployer.employer.name} company summary`}>
                  <EmployerTile
                    wrapper={activeEmployer}
                    variant="hero"
                    companyTagColors={companyColorTagsByCompany[normalizeCompanyName(activeEmployer.employer.name)]}
                    isSaved={savedEmployerNames.has(activeEmployer.employer.name)}
                    onToggleSave={handleToggleSavedEmployer}
                  />
                </section>
              )}

              {activeRoute === 'saved-employers' && savedEmployers.length > 0 && (
                <section className="job-grid" aria-label="Saved employers">
                  {savedEmployers.map((wrapper) => (
                    <EmployerTile
                      key={wrapper.employer.name}
                      wrapper={wrapper}
                      onOpen={handleOpenEmployer}
                      companyTagColors={companyColorTagsByCompany[normalizeCompanyName(wrapper.employer.name)]}
                      isSaved
                      onToggleSave={handleToggleSavedEmployer}
                    />
                  ))}
                </section>
              )}

              {activeRoute === 'companies' && !activeCompanyName && employers.length > 0 && (
                <section className="job-grid" aria-label="Matching employers">
                  {employers.map((wrapper) => (
                    <EmployerTile
                      key={wrapper.employer.name}
                      wrapper={wrapper}
                      onOpen={handleOpenEmployer}
                      companyTagColors={companyColorTagsByCompany[normalizeCompanyName(wrapper.employer.name)]}
                      isSaved={savedEmployerNames.has(wrapper.employer.name)}
                      onToggleSave={handleToggleSavedEmployer}
                    />
                  ))}
                </section>
              )}

              {activeRoute !== 'companies' && heroJob && (
                <section className="hero-job" aria-label="Highest match score">
                  {renderJobTile(heroJob, 'hero')}
                </section>
              )}

              {(activeRoute !== 'companies' || Boolean(activeCompanyName)) && gridJobs.length > 0 && (
                <section className="job-grid" aria-label="Matching jobs">
                  {gridJobs.map((wrapper) => renderJobTile(wrapper, 'card'))}
                </section>
              )}

              {((activeRoute === 'companies' && !activeCompanyName) ? employers.length === 0 : activeRoute === 'saved-employers' ? savedEmployers.length === 0 : visibleJobs.length === 0) && (
                <p className="content__empty">
                  {activeRoute === 'saved-employers'
                    ? 'You have not saved any employers yet.'
                    : activeRoute === 'companies'
                    ? activeCompanyName
                      // A keyword can hide every job of an employer that has some: say so, and offer the way back.
                      ? hasTextQuery && companyJobsTotalBeforeQuery > 0
                        ? (
                          <>
                            This search returned no results.{' '}
                            <button type="button" className="content__empty-reset" onClick={() => setEmployerDetailSearchQuery('')}>
                              Reset search
                            </button>
                          </>
                        )
                        : `No jobs are currently available for ${activeCompanyName}.`
                      : hasTextQuery
                        ? 'No employers matched this search.'
                        : 'No employers are available.'
                    : activeRoute === 'saved'
                    ? "You haven't saved any jobs yet. Bookmark a job from Jobs to see it here."
                    : hasTextQuery
                      ? 'No jobs matched this search. Try a different keyword or location.'
                      : 'Search for a job title, company, or skill to get started.'}
                </p>
              )}

              {(activeRoute === 'jobs' || activeRoute === 'companies') && (
                <Pagination
                  currentPage={currentPage}
                  totalItems={isEmployerBrowseRoute ? employerTotalItems : activeRoute === 'companies' ? companyJobsTotal : totalItems}
                  itemsPerPage={itemsPerPage}
                  onPageChange={handlePageChange}
                />
              )}
            </>
          )}

          <footer className="app-legal-footer">
            <p>Open source issues and project descriptions are aggregated from public sources for informational and analytical purposes. All trademarks and company names belong to their respective owners.</p>
            <p>
              {SCORING_DISCLAIMER}{' '}
              <a
                href="/legal"
                onClick={(event) => {
                  event.preventDefault()
                  sitePage.open('legal')
                }}
              >
                Methodology &amp; disclaimers
              </a>
            </p>
          </footer>
        </main>
      </div>

      {/* The index's size, at the page's bottom right (the owner's ask, 2026-10-10; it was the sidebar footer's first line). */}
      {totalJobsInDb > 0 && !isTrackerOpen && (
        <div className="site-totals" aria-label="Index size">
          {`${totalJobsInDb.toLocaleString()} jobs • ${totalEmployersInDb.toLocaleString()} employers • ${totalSourcesInDb.toLocaleString()} sources`}
        </div>
      )}

      <DailyScoreHud
        scorePoints={todayScorePoints}
        jobsViewedToday={todayJobsViewed}
        commentsWrittenToday={todayCommentsWritten}
        userCreatedJobsToday={todayUserCreatedJobs}
        isExpanded={isTrackerOpen}
        onExpandedChange={setIsTrackerOpen}
      >
        <UserNotesStatsPanel
          visibleJobsCount={visibleJobs.length}
          jobsWithUserNotesCount={jobsWithUserNotesCount}
          userNotesCoveragePercent={userNotesCoveragePercent}
          userScoreValues={userScoreValues}
          dailyNoteAddsByDay={dailyNoteAddsByDay}
          dailyScoreBreakdownByDay={dailyScoreBreakdownByDay}
        />
      </DailyScoreHud>
    </div>
  )
}

export default App
