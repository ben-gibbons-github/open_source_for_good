import LocationList from './LocationList';
import React, { useEffect, useState } from 'react';
import ReactDOM from 'react-dom';
import JobTileDropdown from './JobTileDropdown';
import JobTileStatsPopover from './JobTileStatsPopover';
import type { TotalParts } from './ScoreBreakdown';
import type { CompanyTagColor, JobStatus, JobStatusRecord, UserJobNote } from './ClientSaveLoad';
import { EMPLOYER_IMPACT_CATEGORY_LABELS, EMPLOYER_IMPACT_CATEGORY_SYMBOLS, type EmployerImpactCategory } from './EmployerImpactCategory';
import Icon from './Icon';
import { getScoreTone } from './scoreTone';
import { getScoreColors } from './scoreColors';
import { SOURCE_CREDITS, sourceCreditForJob } from './sourceCredits';
import { withCitations, type CitationSource } from './citationText';
import AdzunaCredit from './AdzunaCredit';
import { ORG_HEALTH, ORG_HEALTH_DEFINITION } from './scoreNames';
import HoverTip from './HoverTip';
import MiddlemanBadge, { type MiddlemanKind } from './MiddlemanBadge';
import LiveHiddenX from './LiveHiddenX';
import { citationSourcesOf } from './citationStandIns';
import { payForVisitor, useExchangeRates, usePayDisplay, type ExchangeRates, type PayDisplay } from './currency';


interface JobScores {
  resume: number;
  impact: number;
  location: number;
  fresh: number;
  audit: number;
  qualityOfLife: number;
  /** 0-1 from the job's pay, when the search weighs salary or bands it (server SalaryScore.ts). */
  salary?: number;
  /** That salary score is from the job's estimated pay. */
  salaryEstimated?: boolean;
}

interface JobAiPayload {
  sources?: CitationSource[];
  /** A results page's stand-in for `sources`: their numbers and employer, loaded when shown (lazyCitationSources.ts). */
  sourceNumbers?: number[];
  sourcesOf?: string;
  /** The employer's pages on review sites its research found (server EmployerScorecardStore.reviewLinks). */
  reviewLinks?: Array<{ site: string; url: string }>;
  /** Dev mode only: why the live site hides this employer (server RedFlagHiding.ts). */
  liveSiteHidden?: string[];
  scoredBy?: { by: string; at?: string };
  readerGrade?: { overall: number; impact: number; org: number; qol: number; readings: number };
  evaluatedAt?: string;
  promptVersion?: string;
  audit?: {
    hasData?: boolean;
    score?: number;
    redFlagScore?: number;
    summary?: string;
    redFlagSummary?: string;
  };
  impact?: {
    hasData?: boolean;
    score?: number;
    summary?: string;
  };
  qualityOfLife?: {
    hasData?: boolean;
    score?: number;
    summary?: string;
  };
}

interface RankedJobWrapper {
  job?: {
    name?: string;
    company_name?: string;
    location?: string;
    remote?: string;
    description?: string;
    /** `description` is only part of the posting: its page doesn't offer the full text to job search engines. */
    description_excerpt?: boolean;
    type?: string;
    /** The scraper component the job came from (see sourceCredits.ts). */
    source?: string;
    source_url?: string;
    posted?: string | Date;
    salary_min?: number;
    salary_max?: number;
    salary_currency?: string;
    salary_period?: string;
    salary_is_estimated?: boolean;
    /** Where the pay came from: the source's own field, the description, or an estimate. */
    salary_source?: 'posted' | 'description' | 'estimated' | 'ai_estimate';
    /** Our estimate from public wage data when the posting gives no pay (the server's salary/SalaryEstimates.ts). */
    salary_estimate?: {
      /** Outside the US: which ILOSTAT figure the estimate rests on, and its year. */
      figure?: 'group' | 'skill' | 'total' | 'occupation' | 'region';
      figureYear?: number;
      /** Which version of the pay estimates made it ('1' from 2026-09-30). */
      version?: string;
      min: number;
      max: number;
      mid: number;
      currency: string;
      period: 'hour' | 'year';
      occupation: string;
      area: string;
      level: string;
      employerFactor?: number;
      employerJobs?: number;
      credit: string;
    };
    /** Metadata tags: strings or [key, value] pairs (seniority, skills, ...). */
    meta?: Array<string | [string, string]>;
    /** The employer shown is a staffing agency or a job board (the server's MiddlemanEmployers.ts). */
    middleman?: MiddlemanKind;
    last_scraped_at?: string | Date;
    /** When a job board last listed it (jobs served from the search index). */
    last_seen_at?: string | Date;
    /** No job board has listed it in 45 days: it may be closed (freshness score 0). */
    is_stale?: boolean;
    /** Its posting page is gone (404 or 410): the job has closed. Shown only with "Show closed jobs" on. */
    is_closed?: boolean;
    ai_summary?: string;
  };
  scores?: JobScores;
  totalScore?: number;
  /** The total on the 0-1 scale as the server ranked it (salary and the layer's weight factors included), 2026-10-16. */
  totalNormalized?: number;
  /** The total's parts as the server ranked it (2026-10-17), for the job tray's total hover. */
  totalParts?: TotalParts;
  debug_flag?: string;
  aiPayload?: JobAiPayload;
  employerImpactCategories?: EmployerImpactCategory[];
  isEligibleForEmployerImpactBadges?: boolean;
  employerImpactBadgeEligibilityReason?: string;
  debugInfo?: {
    lat: number | null;
    lon: number | null;
    location: {
      userLat: number | null;
      userLon: number | null;
      jobLat: number | null;
      jobLon: number | null;
      matchedLocation: string | null;
      locationFallback: string | null;
      userCountry: string | null;
      jobCountry: string | null;
      countryPenalty: string;
      distanceKm: number | null;
      distanceMiles: number | null;
      locationScore: number;
      calculation: string;
    };
    promptVersion: string;
    aiPrompt?: string;
    aiCacheKey?: string;
  };
}

interface ResumeCatalogEntry {
  displayName?: string;
  name?: string;
  id?: string;
}

interface AuditRequestKey {
  source_url?: string;
  name?: string;
  company_name?: string;
}

interface AuditResult {
  auditScore: number;
  auditText: string;
  error?: string;
}

interface ImpactResult {
  ai_impact_score: number;
  ai_impact_summary: string;
  error?: string;
}

interface QualityOfLifeResult {
  employeeQualityOfLifeScore: number;
  employeeQualityOfLifeSummary: string;
  error?: string;
}

interface JobTileProps {
  wrapper?: RankedJobWrapper;
  isUserCreatedJob?: boolean;
  isHiddenJob?: boolean;
  isHiddenCompany?: boolean;
  resumeId?: string;
  resumeText?: string;
  /** The visitor's location, for the job tray's location score breakdown (2026-10-17). */
  locationText?: string;
  resumeDisplayName?: string;
  selectedResumeIds?: string[];
  resumeCatalogById?: Record<string, ResumeCatalogEntry>;
  onAuditRequest?: (key: AuditRequestKey, onResult: (result: AuditResult) => void) => void;
  onRerollAiRequest?: (key: AuditRequestKey, onResult: (result: AuditResult & { error?: string }) => void) => void;
  auditResultOverride?: AuditResult;
  impactResultOverride?: ImpactResult;
  qualityOfLifeResultOverride?: QualityOfLifeResult;
  onHideJob?: (jobUrl?: string) => void;
  onHideCompany?: (companyName?: string) => void;
  onShowJob?: (jobUrl?: string) => void;
  onShowCompany?: (companyName?: string) => void;
  isHighlighted?: boolean;
  onToggleHighlightJob?: (jobUrl?: string) => void;
  jobStatusRecord?: JobStatusRecord;
  onSetJobStatus?: (nextStatus: JobStatus) => void;
  jobUserNote?: UserJobNote;
  companyUserNote?: UserJobNote;
  onSaveUserNote?: (note: UserJobNote) => void;
  onClearUserNote?: () => void;
  onSaveCompanyUserNote?: (note: UserJobNote) => void;
  onClearCompanyUserNote?: () => void;
  companyTagColors?: CompanyTagColor[];
  onSetCompanyTagColors?: (colors: CompanyTagColor[]) => void;
  onAwardReadCompletion?: () => void;
  hasReadCompletionAwarded?: boolean;
  onSaveUserCreatedJobDetails?: (sourceUrl: string, updates: {
    name: string;
    companyName: string;
    location: string;
    remote: string;
    type: string;
    description: string;
  }) => void;
  scoreWeights?: {
    resume: number;
    impact: number;
    location: number;
    fresh: number;
    audit: number;
    qualityOfLife: number;
  };
  searchDebugEnabled?: boolean;
  /** 'hero' renders the wide featured layout shown above the grid. */
  variant?: 'card' | 'hero';
}

const formatScore = (score: number): string => {
  return (score * 100).toFixed(0);
};

const ScoreText: React.FC<{
  score: number | undefined;
  label: string;
  /** Replaces the score line in the tooltip. */
  tooltip?: string;
  /** Shown as a warning: red text, wrapped tooltip. */
  warning?: boolean;
  /** The text may wrap inside its tile (a location list); the others stay on one line. */
  wrap?: boolean;
  children: React.ReactNode;
}> = ({ score, label, tooltip, warning = false, wrap = false, children }) => {
  const scoreLabel = score !== undefined && Number.isFinite(score) ? `${formatScore(score)}%` : 'Unavailable';
  const tooltipText = tooltip ?? `${label} score: ${scoreLabel}`;
  return (
    <HoverTip
      className={`jc-score-text${warning ? ' jc-score-text--warning' : ''}${wrap ? ' jc-score-text--wrap' : ''}`}
      style={warning ? undefined : { color: getScoreColors(score).color }}
      tabIndex={0}
      data-score-text
      aria-label={tooltipText}
      tip={tooltipText}
      tipClassName={warning ? 'hover-tip--wide' : undefined}
    >
      {children}
    </HoverTip>
  );
};

const formatDetectedCountry = (country: string | null): string => {
  return country?.replace(/\b\w/g, (character) => character.toUpperCase()) ?? 'not detected';
};

const getPreview = (value: string, maxLength = 160): string => {
  const normalized = String(value ?? '').replace(/\s+/g, ' ').trim();
  if (!normalized) {
    return '';
  }
  if (normalized.length <= maxLength) {
    return normalized;
  }
  return `${normalized.slice(0, maxLength)}...`;
};

const noteInlineLinkRegex = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s]+)/i;

const trimUrlPunctuation = (rawUrl: string): string => {
  return rawUrl.replace(/[),.;!?]+$/, '');
};

const getFirstLinkFromNotes = (notes?: string): string | null => {
  const text = String(notes ?? '').trim();
  if (!text) {
    return null;
  }

  const match = text.match(noteInlineLinkRegex);
  if (!match) {
    return null;
  }

  const markdownUrl = match[2];
  const rawUrl = match[3];
  const candidate = markdownUrl || rawUrl;
  if (!candidate) {
    return null;
  }

  const cleaned = trimUrlPunctuation(candidate);
  return cleaned || null;
};

const getUserScoreBand = (score: number): 'blue' | 'green' | 'yellow' | 'red' => {
  if (score >= 80) return 'blue';
  if (score >= 60) return 'green';
  if (score >= 40) return 'yellow';
  return 'red';
};

// The job's own fields (location, remote, type) decide first; the description only when they say nothing (2026-10-18: a job
// marked remote showed "(hybrid)" because its description said "hybrid cloud"). As the server's isHybridJob.
const REMOTE_WORDS = /\bremote\b|\banywhere\b|\bdistributed\b|work from home|\bwfh\b/;
const resolveWorkArrangement = (job: RankedJobWrapper['job']): 'remote' | 'hybrid' | 'in-person' => {
  const own = [job?.location, job?.remote, job?.type].map((value) => String(value ?? '').toLowerCase()).join(' ');
  if (/\bhybrid\b/.test(own)) return 'hybrid';
  if (REMOTE_WORDS.test(own)) return 'remote';
  const description = String(job?.description ?? '').toLowerCase();
  if (/\bhybrid\b/.test(description)) return 'hybrid';
  if (REMOTE_WORDS.test(description)) return 'remote';
  return 'in-person';
};

const getSourceHost = (sourceUrl?: string): string => {
  if (!sourceUrl) {
    return 'Source unavailable';
  }
  try {
    return new URL(sourceUrl).hostname.replace(/^www\./, '');
  } catch {
    return 'External posting';
  }
};

const getJobRouteId = (job?: RankedJobWrapper['job']): string => String(job?.source_url ?? '').trim();

/**
 * The open job (and its scroll-to section) live as query params on the current hash — e.g.
 * "#/saved?job=<url>&section=impact" — rather than as their own path segment. That way opening or
 * closing a job never overwrites the route path, which previously flipped the active tab to Discover
 * (the router treated any unrecognized path segment, including "job", as "go to jobs").
 */
const buildJobRouteHash = (jobId: string, section?: string): string => {
  const currentHash = typeof window === 'undefined' ? '' : window.location.hash;
  const base = currentHash.split('?')[0] || '#/jobs';
  const params = new URLSearchParams(currentHash.split('?')[1] ?? '');
  params.set('job', jobId);
  if (section) {
    params.set('section', section);
  } else {
    params.delete('section');
  }
  const search = params.toString();
  return `${base}${search ? `?${search}` : ''}`;
};

/** Strips the job/section params from the current hash, leaving the route path and any other params intact. */
const buildHashWithoutJobRoute = (): string => {
  const currentHash = typeof window === 'undefined' ? '' : window.location.hash;
  const base = currentHash.split('?')[0] || '#/jobs';
  const params = new URLSearchParams(currentHash.split('?')[1] ?? '');
  params.delete('job');
  params.delete('section');
  const search = params.toString();
  return `${base}${search ? `?${search}` : ''}`;
};

const parseJobRouteFromHash = (hashValue = typeof window === 'undefined' ? '' : window.location.hash): { jobId: string; section?: string } | null => {
  const params = new URLSearchParams(hashValue.split('?')[1] ?? '');
  const jobId = params.get('job');
  if (!jobId) {
    return null;
  }
  return {
    jobId,
    section: params.get('section') ?? undefined,
  };
};

const formatRelativeDays = (date: Date): string => {
  const days = Math.floor((Date.now() - date.getTime()) / 86_400_000);
  if (days <= 0) return 'today';
  if (days === 1) return '1 day ago';
  if (days < 60) return `${days} days ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months} months ago`;
  const years = Math.floor(days / 365);
  return years === 1 ? '1 year ago' : `${years} years ago`;
};

const parseValidDate = (value: string | Date | undefined): Date | null => {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isFinite(parsed.getTime()) ? parsed : null;
};

type SalaryJob = NonNullable<RankedJobWrapper['job']> | undefined;

const isEstimatedSalary = (job: SalaryJob): boolean =>
  Boolean(job?.salary_is_estimated) || job?.salary_source === 'estimated' || job?.salary_source === 'ai_estimate';

/**
 * The job with our estimated pay in the salary fields when it posts none (marked as an estimate, so it shows "est."):
 * pay an employer or another site gave always wins.
 */
const withEstimatedSalary = (job: SalaryJob): SalaryJob => {
  const estimate = job?.salary_estimate;
  const hasPay = (typeof job?.salary_min === 'number' && job.salary_min > 0) || (typeof job?.salary_max === 'number' && job.salary_max > 0);
  if (!job || !estimate || hasPay) return job;
  return { ...job, salary_min: estimate.min, salary_max: estimate.max, salary_currency: estimate.currency, salary_period: estimate.period, salary_source: 'ai_estimate' };
};

/** What our estimate is based on, for its hover text. */
const salaryEstimateNote = (job: SalaryJob): string | undefined => {
  const estimate = job?.salary_estimate;
  const hasPay = (typeof job?.salary_min === 'number' && job.salary_min > 0) || (typeof job?.salary_max === 'number' && job.salary_max > 0);
  if (!estimate || hasPay) return undefined;
  const where = estimate.area === 'US' ? 'the US' : estimate.area;
  const employer = estimate.employerFactor
    ? ` Adjusted to this employer's posted pay on ${estimate.employerJobs ?? 'other'} other job${estimate.employerJobs === 1 ? '' : 's'} (×${estimate.employerFactor}).`
    : '';
  const version = estimate.version ? ` (Pay estimate v${estimate.version}.)` : '';
  // Outside the US: which of the country's figures it rests on (python/world_wages.py).
  const figure = estimate.figure
    ? estimate.figure === 'occupation'
      ? ` From ${where}'s survey of the occupation's average pay${estimate.figureYear ? ` (${estimate.figureYear})` : ''}.`
      : ` From ${where}'s average earnings ${estimate.figure === 'group' ? "in the occupation's group" : estimate.figure === 'skill' ? "at the occupation's skill level" : estimate.figure === 'region' ? "in neighbouring countries (this country has no data of its own)" : 'of all employees'}${estimate.figureYear ? ` (${estimate.figureYear})` : ''}.`
    : '';
  return `Estimated for ${estimate.occupation || 'this occupation'} (${estimate.level} level) in ${where}.${figure}${employer} ${estimate.credit}${version}`;
};

/** Where a tile's pay comes from: the employer's posting, or an estimate (ours, or the job site's). */
const salaryOrigin = (job: SalaryJob): { kind: 'employer' | 'estimate'; title: string; detail?: string } => {
  const ours = salaryEstimateNote(job);
  if (ours) return { kind: 'estimate', title: 'Estimated from public salary data', detail: ours };
  if (isEstimatedSalary(job)) {
    const site = (job?.source && SOURCE_CREDITS[job.source]?.label) || 'the job site';
    return { kind: 'estimate', title: `Estimated by ${site}`, detail: 'Not pay posted by the employer.' };
  }
  if (job?.salary_source === 'description') return { kind: 'employer', title: "Salary from the employer's posting", detail: 'Found in the job description.' };
  return { kind: 'employer', title: "Salary from the employer's posting" };
};

/** The tile's pay, coloured by where it comes from, with a hover note saying which. */
const SalaryText: React.FC<{ job: SalaryJob; label: string; scores?: JobScores }> = ({ job, label, scores }) => {
  const origin = salaryOrigin(job);
  const scoreLine = typeof scores?.salary === 'number'
    ? `Salary score ${Math.round(scores.salary * 100)}/100${scores.salaryEstimated ? ', from the estimated pay' : ''}`
    : '';
  return (
    <HoverTip
      className={`jc-salary jc-salary--${origin.kind}`}
      tabIndex={0}
      aria-label={`${label}. ${origin.title}.${origin.detail ? ` ${origin.detail}` : ''}`}
      tipClassName="hover-tip--salary"
      tip={<><strong>{origin.title}</strong>{origin.detail && <span>{origin.detail}</span>}{scoreLine && <span>{scoreLine}</span>}</>}
    >
      {label}
    </HoverTip>
  );
};

const salaryBounds = (job: SalaryJob): { min: number | null; max: number | null } => ({
  min: typeof job?.salary_min === 'number' && job.salary_min > 0 ? job.salary_min : null,
  max: typeof job?.salary_max === 'number' && job.salary_max > 0 ? job.salary_max : null,
});

/** "$120K", "£45K", "$18.50": short amounts in the posting's currency. */
const formatSalaryShort = (amount: number, currency: string | undefined): string => {
  const compact = amount >= 10_000;
  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: currency || 'USD',
      notation: compact ? 'compact' : 'standard',
      maximumFractionDigits: compact || Number.isInteger(amount) ? 0 : 2,
    }).format(amount);
  } catch {
    return compact ? `$${Math.round(amount / 1000)}K` : `$${Math.round(amount).toLocaleString('en-US')}`;
  }
};

const SALARY_PERIOD_SHORT: Array<[RegExp, string]> = [
  [/month|mo\b/i, '/mo'],
  [/week|wk/i, '/wk'],
  [/day/i, '/day'],
  [/hour|hr/i, '/hr'],
];

/** The tile's pay: "$120K - $150K", "$25/hr", "Up to £30K", with "est." for estimates. */
const formatSalaryShortRange = (job: SalaryJob): string | null => {
  const { min, max } = salaryBounds(job);
  if (min === null && max === null) return null;
  const format = (amount: number) => formatSalaryShort(amount, job?.salary_currency);
  const range = min !== null && max !== null
    ? (min === max ? format(min) : `${format(min)} - ${format(max)}`)
    : min !== null ? `From ${format(min)}` : `Up to ${format(max as number)}`;
  const suffix = SALARY_PERIOD_SHORT.find(([pattern]) => pattern.test(job?.salary_period ?? ''))?.[1] ?? '';
  return `${range}${suffix}${isEstimatedSalary(job) ? ' est.' : ''}`;
};

const SALARY_PERIOD_SUFFIXES: Array<[RegExp, string]> = [
  [/year|annual|yr/i, '/ yr'],
  [/month|mo\b/i, '/ mo'],
  [/week|wk/i, '/ wk'],
  [/day/i, '/ day'],
  [/hour|hr/i, '/ hr'],
];

/** Full salary range for the detail drawer, e.g. "$225,000 – $245,000 / yr". */
const formatSalaryRange = (job: SalaryJob): string | null => {
  const { min, max } = salaryBounds(job);
  if (min === null && max === null) return null;

  let format = (amount: number) => `$${Math.round(amount).toLocaleString('en-US')}`;
  try {
    const formatter = new Intl.NumberFormat('en-US', { style: 'currency', currency: job?.salary_currency || 'USD', maximumFractionDigits: 0 });
    format = (amount: number) => formatter.format(amount);
  } catch {
    // Unknown currency code: keep the plain "$" formatter.
  }

  const range = min !== null && max !== null
    ? (min === max ? format(min) : `${format(min)} – ${format(max)}`)
    : min !== null ? `From ${format(min)}` : `Up to ${format(max as number)}`;
  const suffix = SALARY_PERIOD_SUFFIXES.find(([pattern]) => pattern.test(job?.salary_period ?? ''))?.[1];
  return `${range}${suffix ? ` ${suffix}` : ''}${isEstimatedSalary(job) ? ' (est.)' : ''}`;
};

/** A pay label with the pay in the visitor's currency (and as a yearly amount, if they chose) beside it (currency.ts). */
const withVisitorCurrency = (label: string | null, job: SalaryJob, rates: ExchangeRates | null, short: boolean, display: PayDisplay): string | null => {
  if (!label) return label;
  const { min, max } = salaryBounds(job);
  const converted = payForVisitor(min, max, job?.salary_currency, job?.salary_period, rates, { short, display });
  return converted ? `${label} (${converted})` : label;
};

const JobTile: React.FC<JobTileProps> = ({
  wrapper,
  isUserCreatedJob,
  isHiddenJob,
  isHiddenCompany,
  resumeId,
  resumeText,
  locationText,
  resumeDisplayName,
  selectedResumeIds,
  resumeCatalogById,
  onAuditRequest,
  onRerollAiRequest,
  auditResultOverride,
  impactResultOverride,
  qualityOfLifeResultOverride,
  onHideJob,
  onHideCompany,
  onShowJob,
  onShowCompany,
  isHighlighted,
  onToggleHighlightJob,
  jobStatusRecord,
  onSetJobStatus,
  jobUserNote,
  companyUserNote,
  onSaveUserNote,
  onClearUserNote,
  onSaveCompanyUserNote,
  onClearCompanyUserNote,
  companyTagColors,
  onSetCompanyTagColors,
  onAwardReadCompletion,
  hasReadCompletionAwarded,
  onSaveUserCreatedJobDetails,
  scoreWeights,
  searchDebugEnabled,
  variant = 'card',
}) => {
  const exchangeRates = useExchangeRates();
  const payDisplay = usePayDisplay();
  const job = wrapper?.job;
  const scores = wrapper?.scores;
  const totalScore = wrapper?.totalScore;
  const debugFlag = searchDebugEnabled ? String(wrapper?.debug_flag ?? '').trim() : '';
  const aiPayload = wrapper?.aiPayload;
  const debugInfo = wrapper?.debugInfo;

  // Normalize the total score to the same 0-1 scale used by the category scores.
  const sumOfWeights = scoreWeights
    ? scoreWeights.resume + scoreWeights.impact + scoreWeights.location +
      scoreWeights.fresh + scoreWeights.audit + scoreWeights.qualityOfLife + ((scoreWeights as { salary?: number }).salary ?? 0)
    : 6
  // 2026-10-16: the server's own normalized total when it sends one (this sum leaves out salary and the layer's factors).
  const normalizedTotalScore = typeof wrapper?.totalNormalized === 'number'
    ? wrapper.totalNormalized
    : (totalScore !== undefined && sumOfWeights > 0)
      ? totalScore / sumOfWeights
      : undefined
  const currentJobStatus = jobStatusRecord?.currentStatus ?? 'none';
  const payloadAuditHasData = Boolean(aiPayload?.audit?.hasData);
  const payloadImpactHasData = Boolean(aiPayload?.impact?.hasData);
  const payloadQualityOfLifeHasData = Boolean(aiPayload?.qualityOfLife?.hasData);

  const [auditLoading, setAuditLoading] = useState(false);
  const [rerollLoading, setRerollLoading] = useState(false);
  const [rerollError, setRerollError] = useState<string | null>(null);
  const [auditScore, setAuditScore] = useState<number | null>(null);
  const [auditText, setAuditText] = useState<string | null>(null);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [isStatsPopoverOpen, setIsStatsPopoverOpen] = useState(false);
  const [sectionToScrollTo, setSectionToScrollTo] = useState<string | null>(null);

  const hasJobUserNotes = Boolean(
    jobUserNote && (jobUserNote.notes.length > 0 || jobUserNote.userScore !== null),
  );
  const hasCompanyUserNotes = Boolean(
    companyUserNote && companyUserNote.notes && companyUserNote.notes.length > 0,
  );

  // auditResultOverride comes from the App-level job:audit:result listener;
  // local ack state takes precedence when this tile triggered the audit.
  const resolvedAuditScore =
    auditScore ??
    auditResultOverride?.auditScore ??
    (payloadAuditHasData ? (aiPayload?.audit?.score ?? null) : null);
  const resolvedAuditText =
    auditText ??
    auditResultOverride?.auditText ??
    (payloadAuditHasData ? (String(aiPayload?.audit?.summary ?? '').trim() || null) : null);
  const resolvedAuditError = auditError ?? (auditResultOverride?.error ?? null);

  const handleRunAudit = () => {
    if (!onAuditRequest || auditLoading) return;
    setAuditLoading(true);
    setAuditError(null);
    onAuditRequest(
      { source_url: job?.source_url, name: job?.name, company_name: job?.company_name },
      (result) => {
        setAuditLoading(false);
        if (result.error) {
          setAuditError(result.error);
        } else {
          setAuditScore(result.auditScore);
          setAuditText(result.auditText);
        }
      },
    );
  };

  const handleRerollAi = () => {
    if (!onRerollAiRequest || rerollLoading) return;
    setRerollLoading(true);
    setRerollError(null);
    onRerollAiRequest(
      { source_url: job?.source_url, name: job?.name, company_name: job?.company_name },
      (result) => {
        setRerollLoading(false);
        if (result.error) {
          setRerollError(result.error);
          return;
        }

        setRerollError(null);
        setAuditError(null);
        setAuditScore(result.auditScore);
        setAuditText(result.auditText);
      },
    );
  };

  // An AI score that hasn't been produced yet reaches the search scores as 0: it shows as a dash, not "0.0%".
  const unlessUnscored = (score: number | undefined): number | undefined => (score ? score : undefined);
  const displayedAuditScore = resolvedAuditScore !== null ? resolvedAuditScore / 100 : unlessUnscored(scores?.audit);
  const displayedImpactScore = impactResultOverride
    ? impactResultOverride.ai_impact_score / 100
    : payloadImpactHasData && Number.isFinite(Number(aiPayload?.impact?.score))
      ? Number(aiPayload?.impact?.score) / 100
      : unlessUnscored(scores?.impact);
  const displayedQualityOfLifeScore = qualityOfLifeResultOverride
    ? qualityOfLifeResultOverride.employeeQualityOfLifeScore / 100
    : payloadQualityOfLifeHasData && Number.isFinite(Number(aiPayload?.qualityOfLife?.score))
      ? Number(aiPayload?.qualityOfLife?.score) / 100
      : unlessUnscored(scores?.qualityOfLife);
  const resolvedImpactSummary = (impactResultOverride?.ai_impact_summary ?? aiPayload?.impact?.summary ?? '').trim();
  const resolvedQualityOfLifeSummary = (qualityOfLifeResultOverride?.employeeQualityOfLifeSummary ?? aiPayload?.qualityOfLife?.summary ?? '').trim();
  const normalizedAuditText = String(resolvedAuditText ?? '').trim().toLowerCase();
  const normalizedImpactSummary = resolvedImpactSummary.trim().toLowerCase();

  const auditFailed = Boolean(resolvedAuditError) || normalizedAuditText.includes('searchaudit failed');
  const impactFailed = Boolean(impactResultOverride?.error) || normalizedImpactSummary.includes('searchimpactai failed');

  const hasResolvedAudit = !auditFailed && (
    resolvedAuditScore !== null ||
    normalizedAuditText.length > 0
  );
  const hasResolvedImpact = !impactFailed && (
    Boolean(impactResultOverride) ||
    payloadImpactHasData
  ) && (
    normalizedImpactSummary.length > 0 ||
    Number.isFinite(Number(impactResultOverride?.ai_impact_score)) ||
    (payloadImpactHasData && Number.isFinite(Number(aiPayload?.impact?.score)))
  );
  const isAuditComplete = hasResolvedAudit && hasResolvedImpact;
  const auditNeedsRetry = (auditFailed || impactFailed) && !auditLoading;

  const resumeTooltip = resumeText?.trim().length
    ? `Resume relevance from uploaded resume text: ${getPreview(resumeText, 140)}`
    : 'Resume score is text similarity based. Upload a resume to improve this signal.';
  const impactTooltip = resolvedImpactSummary
    ? `Impact summary: ${getPreview(resolvedImpactSummary, 170)}`
    : 'No impact summary available yet. Score the employer to fill in impact details.';
  const qualityOfLifeTooltip = resolvedQualityOfLifeSummary
    ? `Quality-of-life summary: ${getPreview(resolvedQualityOfLifeSummary, 170)}`
    : 'No quality of life summary available yet. Score the employer to fill in quality of life details.';
  const locationTooltip = `Job location: ${String(job?.location ?? 'Unknown')}. Location score reflects alignment with your selected location.`;
  const auditTooltip = resolvedAuditText
    ? `${ORG_HEALTH} (${ORG_HEALTH_DEFINITION.replace(/, from cited public sources\.$/, '').toLowerCase()}): ${getPreview(resolvedAuditText, 170)}`
    : `No ${ORG_HEALTH} summary available yet. Score the employer to fill it in.`;

  const sourceHost = getSourceHost(job?.source_url);
  const companyNoteLink = getFirstLinkFromNotes(companyUserNote?.notes);
  const jobNoteLink = getFirstLinkFromNotes(jobUserNote?.notes);
  const postedDate = parseValidDate(job?.posted);
  const lastScrapedAt = parseValidDate(job?.last_scraped_at);
  const freshnessDate = postedDate ?? lastScrapedAt;
  // Stale: no job board has listed it for 45 days. Still shown (it can lead to a great company), but
  // flagged, with no freshness credit.
  const isClosed = job?.is_closed === true;
  const isStale = job?.is_stale === true || isClosed;
  const lastSeenAt = parseValidDate(job?.last_seen_at);
  const freshnessLabel = isClosed
    ? 'Closed'
    : freshnessDate
      ? `${postedDate ? 'Posted' : 'Updated'} ${formatRelativeDays(freshnessDate)}${isStale ? ' (stale)' : ''}`
      : isStale ? 'Stale' : null;
  const freshnessTitle = freshnessDate ? freshnessDate.toISOString() : undefined;
  // Credit the source (several license their listings on that condition) and link back to it.
  const sourceCredit = sourceCreditForJob(job?.source, job?.source_url);
  const staleTooltip = isClosed
    ? 'This job has closed: its posting page is gone. Shown because "Show closed jobs" is on.'
    : isStale
    ? `Freshness score: 0%. This job is stale: no job board has listed it ${lastSeenAt ? `since ${lastSeenAt.toLocaleDateString()} (${formatRelativeDays(lastSeenAt)})` : 'in over 45 days'}, so it may already be closed. Proceed with caution.`
    : undefined;

  const getFullAuditText = (): string => {
    if (!resolvedAuditText) {
      return 'No audit available yet.';
    }

    try {
      const parsed = JSON.parse(resolvedAuditText);
      return JSON.stringify(parsed, null, 2);
    } catch {
      return resolvedAuditText;
    }
  };

  const openExternalUrl = (url: string) => {
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const employerImpactCategoryBadges = (wrapper?.employerImpactCategories ?? [])
    .map((category) => ({
      category,
      symbol: EMPLOYER_IMPACT_CATEGORY_SYMBOLS[category],
      label: EMPLOYER_IMPACT_CATEGORY_LABELS[category],
    }))
    .filter((badge) => Boolean(badge.symbol && badge.label));

  const handleNotesBubbleClick = (event: React.MouseEvent<HTMLElement>, url?: string | null) => {
    if (!url) {
      return;
    }
    event.stopPropagation();
    openExternalUrl(url);
  };

  const handleNotesBubbleKeyDown = (event: React.KeyboardEvent<HTMLElement>, url?: string | null) => {
    if (!url) {
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      event.stopPropagation();
      openExternalUrl(url);
    }
  };

  const openStatsPopover = (section?: string, updateRoute = true) => {
    const jobRouteId = getJobRouteId(job);
    const nextHash = jobRouteId ? buildJobRouteHash(jobRouteId, section) : '';
    if (updateRoute && jobRouteId && window.location.hash !== nextHash) {
      window.location.hash = nextHash;
    }
    setSectionToScrollTo(section ?? null);
    setIsStatsPopoverOpen(true);
  };

  useEffect(() => {
    const syncRouteToPopover = () => {
      const route = parseJobRouteFromHash();
      const jobRouteId = getJobRouteId(job);
      if (route && jobRouteId && route.jobId === jobRouteId) {
        openStatsPopover(route.section, false);
      } else if (isStatsPopoverOpen && route?.jobId !== jobRouteId) {
        setIsStatsPopoverOpen(false);
        setSectionToScrollTo(null);
      }
    };

    window.addEventListener('hashchange', syncRouteToPopover);
    syncRouteToPopover();
    return () => window.removeEventListener('hashchange', syncRouteToPopover);
  }, [job?.source_url, isStatsPopoverOpen]);

  const isInteractiveElement = (target: EventTarget | null): boolean => {
    const element = target as HTMLElement | null;
    if (!element) {
      return false;
    }
    return Boolean(
      element.closest('button, a, input, select, textarea, [data-score-text], [role="menu"], [role="menuitem"], [role="listbox"], [role="option"]'),
    );
  };

  const handleTileClick = (event: React.MouseEvent<HTMLDivElement>) => {
    if (isInteractiveElement(event.target)) {
      return;
    }
    openStatsPopover();
  };

  const handleTileKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (isInteractiveElement(event.target)) {
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openStatsPopover();
    }
  };

  const tileStateClass =
    currentJobStatus === 'applied' ? ' jc--applied' :
    currentJobStatus === 'rejected' ? ' jc--rejected' :
    isHighlighted ? ' jc--highlighted' :
    isUserCreatedJob ? ' jc--user-created' :
    ''

  const isHero = variant === 'hero';
  const hasResume = String(resumeText ?? '').trim().length > 0;
  const workArrangement = resolveWorkArrangement(job);
  const place = String(job?.location ?? '').trim();
  const salaryLabel = withVisitorCurrency(formatSalaryShortRange(withEstimatedSalary(job)), withEstimatedSalary(job), exchangeRates, true, payDisplay);
  const toggleSaved = () => onToggleHighlightJob?.(job?.source_url);

  const renderLocation = () => (
    <ScoreText score={scores?.location} label="Location" wrap>
      <LocationList text={place} />{place && ' '}({workArrangement})
    </ScoreText>
  );

  const renderHeroMeta = () => (
    <p className="jc__hero-meta">
      <span>{job?.company_name || 'Company Name'}</span>
      <MiddlemanBadge kind={job?.middleman} className="jc__middleman" />
      <span className="jc__meta-separator" aria-hidden="true"> • </span>{renderLocation()}
      {job?.type && <><span className="jc__meta-separator" aria-hidden="true"> • </span><span>{job.type}</span></>}
      {salaryLabel && <><span className="jc__meta-separator" aria-hidden="true"> • </span><SalaryText job={job} label={salaryLabel} scores={scores} /></>}
    </p>
  );

  // Four headline pills. Location stands in for Resume until a resume is uploaded so the grid stays full.
  const scorePills: Array<{ key: string; label: string; score: number | undefined; tooltip: string; section?: string }> = scores ? [
    hasResume
      ? { key: 'resume', label: 'Resume', score: scores.resume, tooltip: resumeTooltip }
      : { key: 'location', label: 'Location', score: scores.location, tooltip: locationTooltip },
    { key: 'impact', label: 'Impact', score: displayedImpactScore, tooltip: impactTooltip, section: 'impact' },
    { key: 'qol', label: 'QoL', score: displayedQualityOfLifeScore, tooltip: qualityOfLifeTooltip, section: 'qol' },
    { key: 'audit', label: ORG_HEALTH, score: displayedAuditScore, tooltip: auditTooltip, section: 'audit' },
  ] : [];

  const renderScorePills = () => (
    <div className="jc__pills">
      {scorePills.map(({ key, label, score, tooltip, section }) => {
        const value = key === 'audit' && auditLoading
          ? '⏳…'
          : score !== undefined ? `${formatScore(score)}%` : '-';
        const className = `jc-pill jc-pill--${getScoreTone(score)}${section ? ' jc-pill--clickable' : ''}`;
        return section ? (
          <HoverTip
            as="button"
            key={key}
            type="button"
            className={className}
            style={getScoreColors(score)}
            tip={tooltip}
            tipClassName="hover-tip--card"
            onClick={(e) => { e.stopPropagation(); openStatsPopover(section); }}
          >
            <span className="jc-pill__label">{label}</span>
            <span className="jc-pill__value">{value}</span>
          </HoverTip>
        ) : (
          <span key={key} className={className} style={getScoreColors(score)} title={tooltip}>
            <span className="jc-pill__label">{label}</span>
            <span className="jc-pill__value">{value}</span>
          </span>
        );
      })}
    </div>
  );

  const renderMeta = () => (
    <div className="jc__meta">
      <div className="jc__meta-left">
        {freshnessLabel && (
          <ScoreText score={scores?.fresh} label="Freshness" tooltip={staleTooltip} warning={isStale}>
            <span title={isStale ? undefined : freshnessTitle}>{freshnessLabel}</span>
          </ScoreText>
        )}
        {sourceCredit && (job?.source === 'Adzuna' ? (
          <span className="jc__source jc__source--badge" title={sourceCredit.title}><AdzunaCredit sourceUrl={job?.source_url} /></span>
        ) : (
          <a
            className="jc__source"
            href={sourceCredit.href}
            target="_blank"
            rel="noopener"
            title={sourceCredit.title}
            onClick={(event) => event.stopPropagation()}
          >
            {sourceCredit.text}
          </a>
        ))}
      </div>
      <div className="jc__meta-right">
        {searchDebugEnabled && (
          <span
            className={`employer-impact-badge-eligibility${wrapper?.isEligibleForEmployerImpactBadges ? ' employer-impact-badge-eligibility--eligible' : ' employer-impact-badge-eligibility--ineligible'}`}
            tabIndex={0}
          >
            <span aria-hidden="true">{wrapper?.isEligibleForEmployerImpactBadges ? '✓' : '×'}</span>
            <span className="employer-impact-badge-eligibility__tooltip">
              {wrapper?.employerImpactBadgeEligibilityReason ?? 'Badge eligibility unavailable'}
            </span>
          </span>
        )}
        {employerImpactCategoryBadges.length > 0 && (
          <div className="jc__categories" aria-label="Employer impact categories">
            {employerImpactCategoryBadges.map(({ category, symbol, label }) => (
              <HoverTip key={category} className={`jc-category jc-category--${symbol.tone}`} tabIndex={0} aria-label={label} tip={label}>
                <Icon name={symbol.symbol} />
              </HoverTip>
            ))}
          </div>
        )}
      </div>
    </div>
  );

  const renderDropdown = () => (
    <JobTileDropdown
      job={job}
      isHiddenJob={Boolean(isHiddenJob)}
      isHiddenCompany={Boolean(isHiddenCompany)}
      resumeId={resumeId}
      resumeText={resumeText}
      resumeDisplayName={resumeDisplayName}
      selectedResumeIds={selectedResumeIds}
      resumeCatalogById={resumeCatalogById}
      onRunAudit={handleRunAudit}
      canRunAudit={Boolean(onAuditRequest) && !auditLoading && !isAuditComplete}
      auditMenuLabel={auditLoading ? 'Scoring employer…' : isAuditComplete ? 'Employer scored' : auditNeedsRetry ? 'Retry scoring' : 'Score employer'}
      onRerollAi={searchDebugEnabled ? handleRerollAi : undefined}
      canRerollAi={Boolean(searchDebugEnabled && onRerollAiRequest) && !rerollLoading}
      rerollMenuLabel={rerollLoading ? 'Re-rolling AI…' : rerollError ? 'Retry AI re-roll' : 'Re-roll AI scores'}
      onHideJob={onHideJob}
      onHideCompany={onHideCompany}
      onShowJob={onShowJob}
      onShowCompany={onShowCompany}
      isHighlighted={Boolean(isHighlighted)}
      onToggleHighlightJob={toggleSaved}
      companyTagColors={companyTagColors}
      onSetCompanyTagColors={onSetCompanyTagColors}
    />
  );

  const renderUserNotes = () => (
    <>
      {hasCompanyUserNotes && (
        <div
          className={`job-user-notes${companyNoteLink ? ' job-user-notes--link' : ''}`}
          onClick={(event) => handleNotesBubbleClick(event, companyNoteLink)}
          onKeyDown={(event) => handleNotesBubbleKeyDown(event, companyNoteLink)}
          role={companyNoteLink ? 'button' : undefined}
          tabIndex={companyNoteLink ? 0 : undefined}
          title={companyNoteLink ? `Open link: ${companyNoteLink}` : undefined}
        >
          <Icon name="notes" className="job-user-notes-icon" />
          <div className="job-user-notes-content">
          <p className="job-user-notes-kind">Company notes</p>
          {companyUserNote?.notes && (
            <p className="job-user-notes-text">{companyUserNote.notes}</p>
          )}
          </div>
        </div>
      )}

      {hasJobUserNotes && (
        <div
          className={`job-user-notes${jobNoteLink ? ' job-user-notes--link' : ''}`}
          onClick={(event) => handleNotesBubbleClick(event, jobNoteLink)}
          onKeyDown={(event) => handleNotesBubbleKeyDown(event, jobNoteLink)}
          role={jobNoteLink ? 'button' : undefined}
          tabIndex={jobNoteLink ? 0 : undefined}
          title={jobNoteLink ? `Open link: ${jobNoteLink}` : undefined}
        >
          <Icon name="notes" className="job-user-notes-icon" />
          <div className="job-user-notes-content">
          <p className="job-user-notes-kind">Opportunity notes</p>
          {jobUserNote?.userScore !== null && jobUserNote?.userScore !== undefined && (
            <span className={`job-user-score-badge job-user-score-badge--${getUserScoreBand(jobUserNote.userScore)}`}>
              User: {jobUserNote.userScore}
            </span>
          )}
          {jobUserNote?.notes && (
            <p className="job-user-notes-text">{jobUserNote.notes}</p>
          )}
          </div>
        </div>
      )}
    </>
  );

  const titleClassName = `jc__title${hasReadCompletionAwarded ? ' jc__title--viewed' : ''}`;
  // The employer's Impact summary when there is one (2026-10-20, the owner: "display the impact summary (when available)
  // instead of the audit summary"), else its audit summary, both with their citation markers, else the posting's text. The
  // AI line (AiProvenance) is left off tiles to keep them quiet; the slide-in and the employer page carry it.
  const aiDescription = (!impactFailed ? resolvedImpactSummary : '') || (!auditFailed ? String(resolvedAuditText ?? '').trim() : '');
  const description = aiDescription
    ? withCitations(aiDescription, citationSourcesOf(aiPayload), 'tile')
    : String(job?.description ?? '').trim() || String(job?.type ?? '').trim();

  return (
    <div
      className={`jc jc--${variant}${tileStateClass}`}
      onClick={handleTileClick}
      role="button"
      tabIndex={0}
      onKeyDown={handleTileKeyDown}
      aria-label={`Open details for ${job?.name ?? 'job'}`}
    >
      {debugFlag && (
        <div className="job-tile-debug-flag" aria-label={debugFlag}>
          {debugFlag}
        </div>
      )}
      <LiveHiddenX reasons={aiPayload?.liveSiteHidden} />
      {isHiddenJob && (
        <div className="job-tile-hidden-flag" aria-label="Hidden opportunity">
          <Icon name="visibility_off" />
        </div>
      )}
      {debugInfo !== undefined && (
        <div className="job-debug-icon" onClick={(e) => e.stopPropagation()} role="presentation">
          <svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false" fill="currentColor">
            <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm.75 10.5h-1.5v-5h1.5v5zm0-6.5h-1.5V3.5h1.5V5z"/>
          </svg>
          <div className="job-debug-icon__tooltip">
            <div className="job-debug-icon__prompt-label job-debug-icon__prompt-label--first">Distance from user search</div>
            <div className="job-debug-icon__row"><span>user lat / lon</span><span>{typeof debugInfo.location.userLat === 'number' && typeof debugInfo.location.userLon === 'number' ? `${debugInfo.location.userLat.toFixed(5)}, ${debugInfo.location.userLon.toFixed(5)}` : '—'}</span></div>
            <div className="job-debug-icon__row"><span>job lat / lon</span><span>{typeof debugInfo.location.jobLat === 'number' && typeof debugInfo.location.jobLon === 'number' ? `${debugInfo.location.jobLat.toFixed(5)}, ${debugInfo.location.jobLon.toFixed(5)}` : '—'}</span></div>
            {debugInfo.location.matchedLocation && <div className="job-debug-icon__row"><span>matched location</span><span>{debugInfo.location.matchedLocation}</span></div>}
            {debugInfo.location.locationFallback && <div className="job-debug-icon__row"><span>fallback location</span><span>{debugInfo.location.locationFallback}</span></div>}
            <div className="job-debug-icon__row"><span>job country</span><span>{formatDetectedCountry(debugInfo.location.jobCountry)}</span></div>
            <div className="job-debug-icon__row"><span>search country</span><span>{formatDetectedCountry(debugInfo.location.userCountry)}</span></div>
            <div className="job-debug-icon__row"><span>country weighting</span><span>{debugInfo.location.countryPenalty}</span></div>
            <div className="job-debug-icon__row"><span>distance</span><span>{typeof debugInfo.location.distanceMiles === 'number' && typeof debugInfo.location.distanceKm === 'number' ? `${debugInfo.location.distanceMiles.toFixed(1)} mi / ${debugInfo.location.distanceKm.toFixed(1)} km` : 'not calculated'}</span></div>
            <div className="job-debug-icon__row"><span>location score</span><span>{debugInfo.location.locationScore.toFixed(4)}</span></div>
            <div className="job-debug-icon__calculation">{debugInfo.location.calculation}</div>
            <div className="job-debug-icon__row"><span>prompt version</span><span>{debugInfo.promptVersion}</span></div>
            {debugInfo.aiCacheKey && (
              <div className="job-debug-icon__row" style={{ alignItems: 'flex-start' }}>
                <span>AI lookup key</span>
                <span style={{ wordBreak: 'break-all', textAlign: 'right' }}>{debugInfo.aiCacheKey}</span>
              </div>
            )}
            <div className="job-debug-icon__prompt-label">AI search prompt</div>
            <div className="job-debug-icon__prompt">
              {debugInfo.aiPrompt?.trim() || 'Not saved for legacy company data.'}
            </div>
          </div>
        </div>
      )}
      {(isClosed || isUserCreatedJob || currentJobStatus !== 'none' || (Array.isArray(companyTagColors) && companyTagColors.length > 0) || Boolean(aiPayload?.liveSiteHidden?.length)) && (
        <div className="job-tile-flags" aria-hidden="true">
          {/* Only reaches a tile with "Show closed jobs" on: the server leaves closed jobs out otherwise. */}
          {isClosed && (
            <span className="job-tile-status-badge job-tile-status-badge--closed">
              <Icon name="block" />
              closed
            </span>
          )}
          {Boolean(aiPayload?.liveSiteHidden?.length) && (
            <span className="job-tile-status-badge job-tile-status-badge--live-hidden" title={`Hidden on the live site: ${aiPayload?.liveSiteHidden?.join('; ')}`}>
              hidden on live site
            </span>
          )}
          {isUserCreatedJob && (
            <span className="job-tile-status-badge job-tile-status-badge--user-created">user created</span>
          )}
          {currentJobStatus !== 'none' && (
            <span className={`job-tile-status-badge job-tile-status-badge--${currentJobStatus}`}>
              {currentJobStatus}
            </span>
          )}
          {Array.isArray(companyTagColors) && companyTagColors.map((color) => (
            <span key={color} className={`job-tile-flag job-tile-flag--${color}`} />
          ))}
        </div>
      )}
      {typeof companyUserNote?.userScore === 'number' && (
        <div className={`job-tile-score-flag job-tile-score-flag--${getUserScoreBand(companyUserNote.userScore)}`} aria-label={`User score: ${companyUserNote.userScore}`}>
          User: {companyUserNote.userScore}
        </div>
      )}

      {isHero ? (
        <>
          <div className="jc__hero-top">
            <div className="jc__hero-main">
              <h2 className={titleClassName}>{job?.name || 'Job Title'}</h2>
              {renderHeroMeta()}
              {renderUserNotes()}
              <p className="jc__description">{description}</p>
            </div>
            <div className="jc__hero-actions">
              {renderDropdown()}
              <button
                type="button"
                className="jc-btn"
                onClick={(e) => { e.stopPropagation(); toggleSaved(); }}
                aria-pressed={Boolean(isHighlighted)}
              >
                {isHighlighted ? 'Saved' : 'Save Role'}
              </button>
              {job?.source_url ? (
                <a
                  className="jc-btn jc-btn--primary"
                  href={job.source_url}
                  title={`Open posting on ${sourceHost}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                >
                  Apply Now
                </a>
              ) : (
                <button type="button" className="jc-btn jc-btn--primary" disabled>Apply Now</button>
              )}
            </div>
          </div>
          {scores && (
            <div className="jc__hero-scores">
              <div className="jc__hero-lead">
                <span className="jc__scores-label">Match Scores:</span>
                {normalizedTotalScore !== undefined && (
                  <span className="jc__total">Total: <strong>{formatScore(normalizedTotalScore)}%</strong></span>
                )}
              </div>
              {renderScorePills()}
              {renderMeta()}
            </div>
          )}
          {!scores && renderMeta()}
        </>
      ) : (
        <>
          <div className="jc__head">
            <h2 className={titleClassName}>{job?.name || 'Job Title'}</h2>
            <div className="jc__actions">
              <button
                type="button"
                className={`jc__icon-btn${isHighlighted ? ' jc__icon-btn--saved' : ''}`}
                title={isHighlighted ? 'Saved job' : 'Save job'}
                aria-label={isHighlighted ? 'Remove saved job' : 'Save job'}
                aria-pressed={Boolean(isHighlighted)}
                onClick={(e) => { e.stopPropagation(); toggleSaved(); }}
              >
                <Icon name={isHighlighted ? 'bookmark' : 'bookmark_border'} filled={Boolean(isHighlighted)} />
              </button>
              {renderDropdown()}
            </div>
          </div>

          <p className="jc__company">
            <strong>{job?.company_name || 'Company Name'}</strong>
            <MiddlemanBadge kind={job?.middleman} className="jc__middleman" />
            <span className="jc__dot" aria-hidden="true" />{renderLocation()}
            {salaryLabel && <><span className="jc__dot" aria-hidden="true" /><SalaryText job={job} label={salaryLabel} scores={scores} /></>}
          </p>

          <div className="jc__body">
            {renderUserNotes()}
            <p className="jc__description">{description}</p>
          </div>

          <div className="jc__footer">
            {scores && (
              <>
                <div className="jc__scores-header">
                  <span className="jc__scores-label">Match Scores:</span>
                  {normalizedTotalScore !== undefined && (
                    <span className="jc__total">Total: <strong>{formatScore(normalizedTotalScore)}%</strong></span>
                  )}
                </div>
                {renderScorePills()}
              </>
            )}
            {renderMeta()}
          </div>
        </>
      )}

      {ReactDOM.createPortal(
        <JobTileStatsPopover
          isOpen={isStatsPopoverOpen}
          onClose={() => {
            setIsStatsPopoverOpen(false);
            setSectionToScrollTo(null);
            const route = parseJobRouteFromHash();
            if (route?.jobId === getJobRouteId(job)) {
              window.location.hash = buildHashWithoutJobRoute();
            }
          }}
          sectionToScrollTo={sectionToScrollTo}
          isUserCreatedJob={isUserCreatedJob}
          jobName={job?.name}
          jobSourceUrl={job?.source_url}
          jobSource={job?.source}
          companyName={job?.company_name}
          middleman={job?.middleman}
          location={job?.location}
          workArrangement={workArrangement}
          jobType={job?.type}
          remote={job?.remote}
          jobDescription={job?.description}
          jobDescriptionIsExcerpt={Boolean(job?.description_excerpt)}
          jobSummary={job?.ai_summary}
          freshnessLabel={freshnessLabel}
          freshnessWarning={staleTooltip}
          salaryLabel={withVisitorCurrency(formatSalaryRange(withEstimatedSalary(job)), withEstimatedSalary(job), exchangeRates, false, payDisplay)}
          salaryTip={salaryOrigin(job)}
          totalScore={normalizedTotalScore}
          totalParts={wrapper?.totalParts}
          locationText={locationText}
          resumeScore={scores?.resume}
          impactScore={displayedImpactScore}
          qualityOfLifeScore={displayedQualityOfLifeScore}
          locationScore={scores?.location}
          freshScore={scores?.fresh}
          salaryScore={scores?.salary}
          salaryEstimated={scores?.salaryEstimated}
          auditScore={displayedAuditScore}
          jobStatusRecord={jobStatusRecord}
          impactSummary={resolvedImpactSummary}
          qualityOfLifeSummary={resolvedQualityOfLifeSummary}
          citationSources={citationSourcesOf(aiPayload)}
          reviewLinks={aiPayload?.reviewLinks}
          aiEvaluatedAt={aiPayload?.evaluatedAt}
          fullAuditText={getFullAuditText()}
          jobUserNote={jobUserNote}
          companyUserNote={companyUserNote}
          companyTagColors={companyTagColors}
          onSaveUserNote={onSaveUserNote}
          onClearUserNote={onClearUserNote}
          onSaveCompanyUserNote={onSaveCompanyUserNote}
          onClearCompanyUserNote={onClearCompanyUserNote}
          onSetCompanyTagColors={onSetCompanyTagColors}
          onSetJobStatus={onSetJobStatus}
          onAwardReadCompletion={onAwardReadCompletion}
          resumeId={resumeId}
          resumeText={resumeText}
          resumeDisplayName={resumeDisplayName}
          selectedResumeIds={selectedResumeIds}
          resumeCatalogById={resumeCatalogById}
          onRunAudit={handleRunAudit}
          canRunAudit={Boolean(onAuditRequest) && !auditLoading && !isAuditComplete}
          auditMenuLabel={auditLoading ? 'Scoring employer…' : isAuditComplete ? 'Employer scored' : auditNeedsRetry ? 'Retry scoring' : 'Score employer'}
          onHideJob={onHideJob}
          onHideCompany={onHideCompany}
          isHighlighted={Boolean(isHighlighted)}
          onToggleHighlightJob={() => onToggleHighlightJob?.(job?.source_url)}
          onSaveUserCreatedJobDetails={
            job?.source_url && onSaveUserCreatedJobDetails
              ? (updates) => onSaveUserCreatedJobDetails(job.source_url!, updates)
              : undefined
          }
        />,
        document.body,
      )}
    </div>
  );
};

export default JobTile;
