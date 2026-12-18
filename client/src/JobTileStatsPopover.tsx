import LocationList from './LocationList';
import React, { useEffect, useRef, useState } from 'react';
import SlideOver from './SlideOver';
import Icon from './Icon';
import HoverTip from './HoverTip';
import JobTileDropdown from './JobTileDropdown';
import type { CompanyTagColor, JobStatus, JobStatusRecord, UserJobNote } from './ClientSaveLoad';
import { getScoreTone } from './scoreTone';
import { getScoreColors } from './scoreColors';
import { sourceCreditForJob } from './sourceCredits';
import { SCORING_DISCLAIMER, SCORING_DISCLAIMER_TITLE } from './scoringDisclaimer';
import { citedSourcesIn, withCitations, type CitationSource } from './citationText';
import { ReadMoreBlock, ReadMoreSummary } from './ReadMore';
import SourcesDisclosure from './SourcesDisclosure';
import AiProvenance, { SummaryFoot } from './AiProvenance';
import AdzunaCredit from './AdzunaCredit';
import ScoreMatrixLink from './ScoreMatrixLink';
import MiddlemanBadge, { type MiddlemanKind } from './MiddlemanBadge';
import EmployerReviewLinks from './EmployerReviewLinks';
import { FreshBreakdown, LocationBreakdown, ResumeBreakdown, SalaryBreakdown, TotalBreakdown, type JobScoreBreakdown, type TotalParts } from './ScoreBreakdown';
import { socket } from './socket';
import './JobTileStatsPopover.css';

/** The salary with the job tile's hover note (where the pay comes from), when there is one. */
/** "Salary score 80/100" (and whether it comes from an estimate), shown in every salary hover (the owner, 2026-10-16). */
export function salaryScoreLine(score?: number, estimated?: boolean): string {
  return typeof score === 'number' ? `Salary score ${Math.round(score * 100)}/100${estimated ? ', from the estimated pay' : ''}` : '';
}

function SalaryHover({ tip, label, children, score, estimated }: { tip?: { title: string; detail?: string }; label: string; children: React.ReactNode; score?: number; estimated?: boolean }) {
  const scoreLine = salaryScoreLine(score, estimated);
  if (!tip && !scoreLine) return <>{children}</>;
  return (
    <HoverTip
      tabIndex={0}
      aria-label={`${label}.${tip ? ` ${tip.title}.` : ''}${tip?.detail ? ` ${tip.detail}` : ''}${scoreLine ? ` ${scoreLine}.` : ''}`}
      // Over the drawer (9000), or the tip opens behind it (2026-10-19, the owner: hovering the salary should show its
      // source and score).
      tipClassName="hover-tip--salary hover-tip--over-drawer"
      tip={<>{tip && <strong>{tip.title}</strong>}{tip?.detail && <span>{tip.detail}</span>}{scoreLine && <span>{scoreLine}</span>}</>}
    >
      {children}
    </HoverTip>
  );
}
import { ORG_HEALTH, ORG_HEALTH_DEFINITION } from './scoreNames';

interface JobTileStatsPopoverProps {
  isOpen: boolean;
  onClose: () => void;
  isUserCreatedJob?: boolean;
  jobName?: string;
  jobSourceUrl?: string;
  /** The scraper component the job came from, for its credit (sourceCredits.ts). */
  jobSource?: string;
  companyName?: string;
  /** The employer shown is a staffing agency or a job board: labelled beside "Match Scores". */
  middleman?: MiddlemanKind;
  location?: string;
  workArrangement?: 'remote' | 'hybrid' | 'in-person';
  jobType?: string;
  remote?: string;
  jobDescription?: string;
  /** The description is an excerpt (or empty): the full posting is on the source's site. */
  jobDescriptionIsExcerpt?: boolean;
  jobSummary?: string;
  /** e.g. "Posted 4 days ago" */
  freshnessLabel?: string | null;
  /** Set when the job is stale: why, shown on hover (the label turns red). */
  freshnessWarning?: string;
  /** Full salary range, e.g. "$225,000 – $245,000 / yr" */
  salaryLabel?: string | null;
  /** Where the pay comes from: the job tile's salary hover, shown here too (the owner's ask, 2026-10-05). */
  salaryTip?: { kind: 'employer' | 'estimate'; title: string; detail?: string };
  totalScore?: number;
  /** The total's parts as the server ranked it, for the total's breakdown (ScoreBreakdown.tsx). */
  totalParts?: TotalParts;
  /** The visitor's location, for the location score's breakdown. */
  locationText?: string;
  resumeScore?: number;
  impactScore?: number;
  qualityOfLifeScore?: number;
  locationScore?: number;
  freshScore?: number;
  auditScore?: number;
  /** 0-1 from the job's pay, sent when the search weighs salary (server SalaryScore.ts); estimated pay when salaryEstimated. */
  salaryScore?: number;
  salaryEstimated?: boolean;
  jobStatusRecord?: JobStatusRecord;
  impactSummary?: string;
  qualityOfLifeSummary?: string;
  /** The sources the employer summaries cite as [n] (citation popovers). */
  citationSources?: CitationSource[];
  /** The employer's pages on review sites its research found; Indeed and Glassdoor searches fill in the rest. */
  reviewLinks?: Array<{ site: string; url: string }>;
  /** When the employer's summaries were written (YYYY-MM-DD), for the line beside their sources. */
  aiEvaluatedAt?: string;
  fullAuditText: string;
  jobUserNote?: UserJobNote;
  companyUserNote?: UserJobNote;
  companyTagColors?: CompanyTagColor[];
  onSaveUserNote?: (note: UserJobNote) => void;
  onClearUserNote?: () => void;
  onSaveCompanyUserNote?: (note: UserJobNote) => void;
  onClearCompanyUserNote?: () => void;
  onSetCompanyTagColors?: (colors: CompanyTagColor[]) => void;
  onSetJobStatus?: (nextStatus: JobStatus) => void;
  onAwardReadCompletion?: () => void;
  sectionToScrollTo?: string | null;
  // Dropdown action props
  resumeId?: string;
  resumeText?: string;
  resumeDisplayName?: string;
  selectedResumeIds?: string[];
  resumeCatalogById?: Record<string, { displayName?: string; name?: string; id?: string }>;
  onRunAudit?: () => void;
  canRunAudit?: boolean;
  auditMenuLabel?: string;
  onHideJob?: (jobUrl?: string) => void;
  onHideCompany?: (companyName?: string) => void;
  isHighlighted?: boolean;
  onToggleHighlightJob?: () => void;
  onSaveUserCreatedJobDetails?: (updates: {
    name: string;
    companyName: string;
    location: string;
    remote: string;
    type: string;
    description: string;
  }) => void;
}

/** The (i) beside "Match Scores": the scoring disclaimer on hover or focus, toggled by a tap or click. */
function ScoringDisclaimerInfo() {
  const [open, setOpen] = useState(false);
  return (
    <span className="jd-info" onMouseLeave={() => setOpen(false)}>
      <button
        type="button"
        className="jd-info__button"
        aria-label={SCORING_DISCLAIMER_TITLE}
        aria-expanded={open}
        aria-describedby="jd-scoring-disclaimer"
        onClick={() => setOpen((value) => !value)}
      >
        <Icon name="info" />
      </button>
      <span id="jd-scoring-disclaimer" role="tooltip" className={`jd-info__tip${open ? ' jd-info__tip--open' : ''}`}>
        <strong>{SCORING_DISCLAIMER_TITLE}:</strong> {SCORING_DISCLAIMER}
      </span>
    </span>
  );
}

// A score the AI hasn't produced yet shows a dash.
const formatPercent = (score?: number): string => {
  if (!Number.isFinite(score)) {
    return '-';
  }
  return `${((score as number) * 100).toFixed(0)}%`;
};

const withFallback = (value?: string): string => {
  const normalized = String(value ?? '').trim();
  return normalized || '—';
};

// Colours are now supplied via getScoreColors() inline styles; no band needed.

const inlineTokenRegex = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s]+)|\*\*([^*]+)\*\*/g;

const splitUrlAndTrailingPunctuation = (rawUrl: string): { url: string; trailing: string } => {
  const match = rawUrl.match(/[),.;!?]+$/);
  if (!match) {
    return { url: rawUrl, trailing: '' };
  }
  return {
    url: rawUrl.slice(0, -match[0].length),
    trailing: match[0],
  };
};

const renderInlineRichText = (line: string, keyPrefix: string): React.ReactNode[] => {
  const output: React.ReactNode[] = [];
  let cursor = 0;
  let tokenIndex = 0;

  inlineTokenRegex.lastIndex = 0;
  let match = inlineTokenRegex.exec(line);
  while (match) {
    const start = match.index;
    const end = start + match[0].length;

    if (start > cursor) {
      output.push(line.slice(cursor, start));
    }

    const markdownLabel = match[1];
    const markdownUrl = match[2];
    const rawUrl = match[3];
    const boldText = match[4];

    if (markdownLabel && markdownUrl) {
      output.push(
        <a
          key={`${keyPrefix}-link-${tokenIndex}`}
          href={markdownUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="job-stats-link"
        >
          {markdownLabel}
        </a>,
      );
    } else if (rawUrl) {
      const { url, trailing } = splitUrlAndTrailingPunctuation(rawUrl);
      output.push(
        <a
          key={`${keyPrefix}-url-${tokenIndex}`}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="job-stats-link"
        >
          {url}
        </a>,
      );
      if (trailing) {
        output.push(trailing);
      }
    } else if (boldText) {
      output.push(
        <strong key={`${keyPrefix}-strong-${tokenIndex}`} className="job-stats-strong">
          {boldText}
        </strong>,
      );
    } else {
      output.push(match[0]);
    }

    cursor = end;
    tokenIndex += 1;
    match = inlineTokenRegex.exec(line);
  }

  if (cursor < line.length) {
    output.push(line.slice(cursor));
  }

  return output;
};

const RichTextBlock: React.FC<{ text?: string; fallback: string; sources?: CitationSource[]; highlight?: number | null }> = ({ text, fallback, sources, highlight = null }) => {
  const content = (text || '').trim();
  const safeContent = content || fallback;
  const paragraphs = safeContent.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);

  return (
    <div className="job-stats-text-block">
      {paragraphs.map((paragraph, paragraphIndex) => {
        const lines = paragraph.split('\n');
        return (
          <p key={`p-${paragraphIndex}`} className="job-stats-paragraph">
            {lines.map((line, lineIndex) => (
              <React.Fragment key={`l-${paragraphIndex}-${lineIndex}`}>
                {lineIndex > 0 ? <br /> : null}
                {renderInlineRichText(line, `p${paragraphIndex}-l${lineIndex}`).flatMap((node, nodeIndex) => (
                  typeof node === 'string' ? withCitations(node, sources, `p${paragraphIndex}-l${lineIndex}-${nodeIndex}`, highlight) : [node]
                ))}
              </React.Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
};

/**
 * An employer summary with its citation markers, and under it the sources it cites (closed until clicked; pointing at a
 * source in the list lights up the markers citing it) and the AI line (AiProvenance).
 */
const CitedSummary: React.FC<{ text?: string; fallback: string; sources?: CitationSource[]; employerName?: string; evaluatedAt?: string; foldLong?: boolean }> = ({ text, fallback, sources, employerName, evaluatedAt, foldLong }) => {
  const [highlight, setHighlight] = useState<number | null>(null);
  const cited = citedSourcesIn(text ?? '', sources);
  return (
    <>
      {foldLong && text?.trim()
        ? <div className="job-stats-text-block"><ReadMoreSummary text={text.trim()} sources={sources} highlight={highlight} keyPrefix="impact" paragraphClassName="job-stats-paragraph" /></div>
        : <RichTextBlock text={text} fallback={fallback} sources={sources} highlight={highlight} />}
      <SummaryFoot>
        <SourcesDisclosure sources={cited} onHighlight={setHighlight} />
        {text?.trim() && <AiProvenance employerName={employerName} evaluatedAt={evaluatedAt} />}
      </SummaryFoot>
    </>
  );
};

const COMPANY_TAG_COLOR_OPTIONS: Array<{ color: CompanyTagColor; label: string }> = [
  { color: 'red', label: 'Red' },
  { color: 'orange', label: 'Orange' },
  { color: 'yellow', label: 'Yellow' },
  { color: 'green', label: 'Green' },
  { color: 'blue', label: 'Blue' },
  { color: 'purple', label: 'Purple' },
];

interface SectionScoreBadgeProps {
  label: string;
  score?: number;
}

const SectionScoreBadge: React.FC<SectionScoreBadgeProps> = ({ label, score }) => {
  return (
    <span className={`jc-pill jd-score jd-score--compact jc-pill--${getScoreTone(score)}`} style={getScoreColors(score)}>
      <span className="jc-pill__label">{label}</span>
      <strong className="jc-pill__value">{formatPercent(score)}</strong>
    </span>
  );
};

const getSourceHost = (sourceUrl?: string): string => {
  if (!sourceUrl) return '';
  try {
    return new URL(sourceUrl).hostname.replace(/^www\./, '');
  } catch {
    return 'source';
  }
};

const getCompanyHref = (companyName: string | undefined): string | null => {
  const normalizedCompanyName = String(companyName ?? '').trim();
  if (!normalizedCompanyName) {
    return null;
  }

  const hashSearch = window.location.hash.split('?')[1] ?? '';
  const params = new URLSearchParams(hashSearch);
  params.set('company', normalizedCompanyName);
  params.delete('job');
  params.delete('section');
  return `#/companies?${params.toString()}`;
};

const JobTileStatsPopover: React.FC<JobTileStatsPopoverProps> = ({
  isOpen,
  onClose,
  isUserCreatedJob,
  jobName,
  jobSourceUrl,
  jobSource,
  companyName,
  middleman,
  location,
  workArrangement,
  jobType,
  remote,
  jobDescription,
  jobDescriptionIsExcerpt,
  jobSummary,
  freshnessLabel,
  freshnessWarning,
  salaryLabel,
  salaryTip,
  totalScore,
  totalParts,
  locationText,
  resumeScore,
  impactScore,
  qualityOfLifeScore,
  locationScore,
  freshScore,
  auditScore,
  salaryScore,
  salaryEstimated,
  jobStatusRecord,
  impactSummary,
  qualityOfLifeSummary,
  citationSources,
  reviewLinks,
  aiEvaluatedAt,
  fullAuditText,
  companyUserNote,
  companyTagColors,
  onSaveCompanyUserNote,
  onClearCompanyUserNote,
  onSetCompanyTagColors,
  onSetJobStatus,
  onAwardReadCompletion,
  sectionToScrollTo,
  resumeId,
  resumeText,
  resumeDisplayName,
  selectedResumeIds,
  resumeCatalogById,
  onRunAudit,
  canRunAudit,
  auditMenuLabel,
  onHideJob,
  onHideCompany,
  isHighlighted,
  onToggleHighlightJob,
  onSaveUserCreatedJobDetails,
}) => {
  const contentRef = useRef<HTMLDivElement>(null);
  const hasAwardedReadBonusRef = useRef(false);
  const hasSeenTopRef = useRef(false);
  const companyNotesDirtyRef = useRef(false);
  const [companyNotesText, setCompanyNotesText] = useState(companyUserNote?.notes ?? '');
  const [companyScoreText, setCompanyScoreText] = useState(
    companyUserNote?.userScore != null ? String(companyUserNote.userScore) : '',
  );
  const [editableJobName, setEditableJobName] = useState(jobName ?? '');
  const [editableCompanyName, setEditableCompanyName] = useState(companyName ?? '');
  const [editableLocation, setEditableLocation] = useState(location ?? '');
  const [editableRemote, setEditableRemote] = useState(remote ?? '');
  const [editableType, setEditableType] = useState(jobType ?? '');
  const [editableDescription, setEditableDescription] = useState(jobDescription ?? '');
  const [selectedJobStatus, setSelectedJobStatus] = useState<JobStatus>(jobStatusRecord?.currentStatus ?? 'none');
  const [isCompanyTagDropdownOpen, setIsCompanyTagDropdownOpen] = useState(false);
  const companyTagDropdownRef = useRef<HTMLDivElement>(null);
  const [isLinkCopied, setIsLinkCopied] = useState(false);

  useEffect(() => {
    if (isOpen) {
      hasAwardedReadBonusRef.current = false;
      hasSeenTopRef.current = false;
      companyNotesDirtyRef.current = false;
      setCompanyNotesText(companyUserNote?.notes ?? '');
      setCompanyScoreText(companyUserNote?.userScore != null ? String(companyUserNote.userScore) : '');
      setEditableJobName(jobName ?? '');
      setEditableCompanyName(companyName ?? '');
      setEditableLocation(location ?? '');
      setEditableRemote(remote ?? '');
      setEditableType(jobType ?? '');
      setEditableDescription(jobDescription ?? '');
      setSelectedJobStatus(jobStatusRecord?.currentStatus ?? 'none');
      setIsCompanyTagDropdownOpen(false);

      window.requestAnimationFrame(() => {
        const container = contentRef.current;
        if (!container || hasAwardedReadBonusRef.current) {
          return;
        }

        if (container.scrollHeight <= container.clientHeight + 4) {
          hasAwardedReadBonusRef.current = true;
          onAwardReadCompletion?.();
        }
      });
    }
  }, [isOpen, companyUserNote, onAwardReadCompletion, jobName, companyName, location, remote, jobType, jobDescription, jobStatusRecord]);

  // Auto-save company notes after a short debounce whenever the user edits them
  useEffect(() => {
    if (!companyNotesDirtyRef.current) return;
    const timer = setTimeout(() => {
      const raw = parseInt(companyScoreText, 10);
      const userScore = Number.isFinite(raw) ? Math.max(0, Math.min(100, raw)) : null;
      onSaveCompanyUserNote?.({ notes: companyNotesText.trim(), userScore });
    }, 600);
    return () => clearTimeout(timer);
  }, [companyNotesText, companyScoreText, onSaveCompanyUserNote]);

  // Scroll to a specific section when the popover opens with a target
  useEffect(() => {
    if (!isOpen || !sectionToScrollTo) return;
    const timer = setTimeout(() => {
      const el = contentRef.current?.querySelector(`#stats-section-${sectionToScrollTo}`);
      el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 120);
    return () => clearTimeout(timer);
  }, [isOpen, sectionToScrollTo]);

  useEffect(() => {
    if (!isCompanyTagDropdownOpen) {
      return;
    }

    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) {
        return;
      }

      if (!companyTagDropdownRef.current?.contains(target)) {
        setIsCompanyTagDropdownOpen(false);
      }
    };

    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [isCompanyTagDropdownOpen]);

  const handleSaveUserCreatedJobDetails = () => {
    const normalizedName = editableJobName.trim();
    const normalizedCompany = editableCompanyName.trim();
    if (!normalizedName || !normalizedCompany) {
      window.alert('Job title and company are required.');
      return;
    }

    onSaveUserCreatedJobDetails?.({
      name: normalizedName,
      companyName: normalizedCompany,
      location: editableLocation.trim() || 'Unknown',
      remote: editableRemote.trim() || 'Unknown',
      type: editableType.trim() || 'Unknown',
      description: editableDescription.trim(),
    });
  };

  const handleJobStatusChange = (nextStatus: JobStatus) => {
    setSelectedJobStatus(nextStatus);
    onSetJobStatus?.(nextStatus);
  };

  const jobStatusHistory = jobStatusRecord?.history ?? [];

  const handleContentScroll = () => {
    const container = contentRef.current;
    if (!container || hasAwardedReadBonusRef.current) {
      return;
    }

    if (container.scrollTop <= 24) {
      hasSeenTopRef.current = true;
    }

    const atBottom = container.scrollTop + container.clientHeight >= container.scrollHeight - 20;
    if (hasSeenTopRef.current && atBottom) {
      hasAwardedReadBonusRef.current = true;
      onAwardReadCompletion?.();
    }
  };

  const handleClearCompanyNotes = () => {
    companyNotesDirtyRef.current = false;
    setCompanyNotesText('');
    setCompanyScoreText('');
    onClearCompanyUserNote?.();
  };

  const selectedCompanyTagColors = Array.isArray(companyTagColors) ? companyTagColors : [];

  const toggleCompanyTagColor = (color: CompanyTagColor) => {
    const next = selectedCompanyTagColors.includes(color)
      ? selectedCompanyTagColors.filter((entry) => entry !== color)
      : [...selectedCompanyTagColors, color];

    const ordered = COMPANY_TAG_COLOR_OPTIONS
      .map((option) => option.color)
      .filter((optionColor) => next.includes(optionColor));

    onSetCompanyTagColors?.(ordered);
  };

  const copyJobLink = async () => {
    if (!jobSourceUrl) {
      return;
    }
    try {
      await navigator.clipboard.writeText(jobSourceUrl);
      setIsLinkCopied(true);
      window.setTimeout(() => setIsLinkCopied(false), 1800);
    } catch {
      window.prompt('Copy job link:', jobSourceUrl);
    }
  };

  const scrollToSection = (section: string) => {
    contentRef.current
      ?.querySelector(`#stats-section-${section}`)
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const openJobListing = () => {
    if (!jobSourceUrl) {
      return;
    }
    window.open(jobSourceUrl, '_blank', 'noopener,noreferrer');
  };

  const companyHref = getCompanyHref(companyName);
  const sourceHost = getSourceHost(jobSourceUrl);
  const sourceCredit = sourceCreditForJob(jobSource, jobSourceUrl);
  // One location text (the owner, 2026-12-10): "Boston", "Boston (remote)", "Boston; Chicago (hybrid)", or the arrangement alone.
  const placeText = String(location ?? '').trim().replace(/\s*\((remote|hybrid)\)$/i, '').replace(/^(fully )?(remote|hybrid)$/i, '');
  const arrangement = workArrangement === 'remote' || workArrangement === 'hybrid' ? workArrangement : '';

  const hasResumeContext = Boolean(
    String(resumeText ?? '').trim()
    || String(resumeDisplayName ?? '').trim()
    || resumeId
    || (Array.isArray(selectedResumeIds) && selectedResumeIds.length > 0)
  );

  // The open score breakdown (2026-10-17), and the server's breakdown of this job's scores, asked for on the first click.
  const [breakdownKey, setBreakdownKey] = useState<string | null>(null);
  const [breakdown, setBreakdown] = useState<JobScoreBreakdown | null>(null);
  const [breakdownError, setBreakdownError] = useState<string | null>(null);
  useEffect(() => { setBreakdown(null); setBreakdownError(null); setBreakdownKey(null); }, [jobSourceUrl, resumeText, locationText]);
  const toggleBreakdown = (key: string) => {
    const next = breakdownKey === key ? null : key;
    setBreakdownKey(next);
    if (!next || next === 'total' || breakdown || !jobSourceUrl) {
      if (next && next !== 'total' && !jobSourceUrl) setBreakdownError('This job has no source address to look it up by.');
      return;
    }
    setBreakdownError(null);
    socket.timeout(30_000).emit('job:scoreBreakdown', { sourceUrl: jobSourceUrl, resumeText, locationText }, (error: Error | null, response?: { result: JobScoreBreakdown | null; error?: string }) => {
      if (error) setBreakdownError('The server didn\u2019t answer. If it was just updated, it needs a restart to give breakdowns.');
      else if (response?.result) setBreakdown(response.result);
      else setBreakdownError(response?.error ?? 'The breakdown could not be worked out.');
    });
  };

  const scoreChips: Array<{ key: string; label: string; score?: number; section?: string; displayValue?: string }> = [
    { key: 'total', label: 'Total', score: totalScore },
    { key: 'resume', label: 'Resume', score: hasResumeContext ? resumeScore : undefined, displayValue: hasResumeContext ? undefined : '??' },
    { key: 'impact', label: 'Impact', score: impactScore, section: 'impact' },
    { key: 'qol', label: 'QoL', score: qualityOfLifeScore, section: 'qol' },
    { key: 'location', label: 'Location', score: locationScore },
    { key: 'fresh', label: 'Fresh', score: freshScore },
    { key: 'audit', label: ORG_HEALTH, score: auditScore, section: 'audit' },
    ...(typeof salaryScore === 'number' ? [{ key: 'salary', label: salaryEstimated ? 'Salary (est.)' : 'Salary', score: salaryScore }] : []),
  ];

  const renderEditableJobFields = () => (
    <div className="job-stats-user-notes-fields jd-card">
      {([
        ['editable-job-name', 'Job title', editableJobName, setEditableJobName],
        ['editable-company-name', 'Company', editableCompanyName, setEditableCompanyName],
        ['editable-job-location', 'Location', editableLocation, setEditableLocation],
        ['editable-job-remote', 'Remote', editableRemote, setEditableRemote],
        ['editable-job-type', 'Type', editableType, setEditableType],
      ] as const).map(([id, label, value, setValue]) => (
        <React.Fragment key={id}>
          <label className="job-stats-user-notes-label" htmlFor={id}>{label}</label>
          <input
            id={id}
            type="text"
            className="job-stats-user-notes-score-input"
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </React.Fragment>
      ))}
      <div className="job-stats-user-notes-actions">
        <button type="button" className="job-stats-user-notes-save-btn" onClick={handleSaveUserCreatedJobDetails}>
          Save job details
        </button>
      </div>
    </div>
  );

  return (
    <SlideOver
      isOpen={isOpen}
      onClose={onClose}
      ariaLabel={`${jobName || 'Job'} details`}
      className="jd"
      contentRef={contentRef}
      onContentScroll={handleContentScroll}
      header={(close) => (
        <div className="jd-topbar">
          <div className="jd-crumbs">
            {companyHref ? (
              <a className="jd-crumbs__company jd-company-link" href={companyHref}>{withFallback(companyName)}</a>
            ) : (
              <span className="jd-crumbs__company">{withFallback(companyName)}</span>
            )}
          </div>
          <div className="jd-topbar__actions">
            <button
              type="button"
              className="jd-icon-btn"
              onClick={copyJobLink}
              disabled={!jobSourceUrl}
              title={isLinkCopied ? 'Link copied' : 'Copy link to job post'}
              aria-label="Copy link to job post"
            >
              <Icon name={isLinkCopied ? 'check' : 'share'} />
            </button>
            <button
              type="button"
              className={`jd-icon-btn${isHighlighted ? ' jd-icon-btn--active' : ''}`}
              onClick={onToggleHighlightJob}
              title={isHighlighted ? 'Saved job' : 'Save job'}
              aria-label={isHighlighted ? 'Remove saved job' : 'Save job'}
              aria-pressed={Boolean(isHighlighted)}
            >
              <Icon name={isHighlighted ? 'bookmark' : 'bookmark_border'} filled={Boolean(isHighlighted)} />
            </button>
            <JobTileDropdown
              className="job-tile-dropdown--inline"
              job={{
                name: jobName,
                company_name: companyName,
                location,
                remote,
                description: jobDescription,
                type: jobType,
                source_url: jobSourceUrl,
              }}
              resumeId={resumeId}
              resumeText={resumeText}
              resumeDisplayName={resumeDisplayName}
              selectedResumeIds={selectedResumeIds}
              resumeCatalogById={resumeCatalogById}
              onRunAudit={onRunAudit}
              canRunAudit={canRunAudit}
              auditMenuLabel={auditMenuLabel}
              onHideJob={onHideJob}
              onHideCompany={onHideCompany}
              isHighlighted={isHighlighted}
              onToggleHighlightJob={onToggleHighlightJob}
              companyTagColors={companyTagColors}
              onSetCompanyTagColors={onSetCompanyTagColors}
            />
            <button
              type="button"
              className="jd-ghost-btn"
              onClick={openJobListing}
              disabled={!jobSourceUrl}
              title={jobSourceUrl ? 'Open source job post' : 'No job URL available'}
              aria-label="Original post"
            >
              <span className="jd-ghost-btn__label">Original Post</span>
              <Icon name="open_in_new" />
            </button>
            <button type="button" className="jd-close" onClick={close} aria-label="Close">
              <Icon name="close" />
            </button>
          </div>
        </div>
      )}
    >
      <div className="jd-content">
        {/* One compact header (the owner, 2026-12-10): the title, then pay, place, type, age and review links on one wrapping line.
            The employer's name is in the bar above. */}
        <section className="jd-hero">
          <h2 className="jd-title">{withFallback(jobName)}</h2>
          <div className="jd-meta">
            {salaryLabel && (
              <SalaryHover tip={salaryTip} label={salaryLabel} score={salaryScore} estimated={salaryEstimated}>
                <strong className="jd-meta__salary">{salaryLabel}</strong>
              </SalaryHover>
            )}
            {(placeText || arrangement) && (
              <span>
                {placeText
                  ? <><LocationList text={placeText} />{arrangement && ` (${arrangement})`}</>
                  : arrangement.charAt(0).toUpperCase() + arrangement.slice(1)}
              </span>
            )}
            {String(jobType ?? '').trim() && <span>{String(jobType).trim()}</span>}
            {freshnessLabel && (
              <span className={freshnessWarning ? 'jd-meta__stale' : undefined} title={freshnessWarning}>{freshnessLabel}</span>
            )}
            <EmployerReviewLinks compact companyName={companyName} found={reviewLinks} />
          </div>
        </section>


        <section className="jd-section jd-section--scores">
          <div className="jd-section__head">
            <div className="jd-section__title">
              <h3 className="jd-eyebrow-title">
                Match Scores
                <ScoringDisclaimerInfo />
              </h3>
              <MiddlemanBadge kind={middleman} className="jd-middleman" tipClassName="hover-tip--over-drawer" />
            </div>
          </div>
          <div className="jd-scores">
            {scoreChips.map(({ key, label, score, section, displayValue }) => {
              const className = `jc-pill jd-score jc-pill--${getScoreTone(score)}`;
              const style = getScoreColors(score);
              const content = (
                <>
                  <span className="jc-pill__label">{label}</span>
                  <strong className="jc-pill__value">{displayValue ?? formatPercent(score)}</strong>
                </>
              );
              if (section) {
                return (
                  <button
                    key={key}
                    type="button"
                    className={`${className} jd-score--link`}
                    style={style}
                    onClick={() => scrollToSection(section)}
                    aria-label={`${label}: jump to details`}
                  >
                    {content}
                  </button>
                );
              }
              // 2026-10-17: Total, Resume, Location, Fresh and Salary open their breakdown below the scores.
              const open = breakdownKey === key;
              return (
                <button
                  key={key}
                  type="button"
                  className={`${className} jd-score--link${open ? ' jd-score--open' : ''}`}
                  style={style}
                  aria-expanded={open}
                  aria-controls="jd-score-breakdown"
                  onClick={() => toggleBreakdown(key)}
                  title={`How the ${label.toLowerCase()} score is worked out`}
                >
                  {content}
                </button>
              );
            })}
          </div>
          {breakdownKey && (
            <div id="jd-score-breakdown" className="jd-card score-breakdown" role="region" aria-label="How this score is worked out">
              <div className="score-breakdown__head">
                <strong>How the {scoreChips.find((chip) => chip.key === breakdownKey)?.label.toLowerCase() ?? ''} score is worked out</strong>
                <button type="button" className="score-breakdown__close" onClick={() => setBreakdownKey(null)} aria-label="Close the breakdown"><Icon name="close" /></button>
              </div>
              {breakdownKey === 'total' ? <TotalBreakdown total={totalScore} totalParts={totalParts} />
                : breakdownError ? <p>{breakdownError}</p>
                : !breakdown ? <p className="score-breakdown__note">Working it out…</p>
                : breakdownKey === 'resume' ? <ResumeBreakdown data={breakdown.resume} />
                : breakdownKey === 'location' ? <LocationBreakdown data={breakdown.location} />
                : breakdownKey === 'fresh' ? <FreshBreakdown data={breakdown.fresh} />
                : breakdownKey === 'salary' ? <SalaryBreakdown data={breakdown.salary} />
                : null}
              {/* Round 10 (2026-12-11): a score a visitor opens says what kind of statement it is, as the summaries do. */}
              <AiProvenance employerName={companyName} />
            </div>
          )}
          {jobSummary && (
            <div className="jd-why">
              <h4><Icon name="star" filled />AI summary</h4>
              <RichTextBlock text={jobSummary} fallback="" />
              <AiProvenance
                employerName={companyName}
                report={{
                  kind: 'job',
                  targetKey: `${jobSource ?? ''}|${jobSourceUrl ?? ''}`,
                  targetLabel: [jobName, companyName, location].filter((part) => String(part ?? '').trim()).join(' · '),
                  ...(jobSourceUrl ? { targetUrl: jobSourceUrl } : {}),
                }}
              />
            </div>
          )}
        </section>

        {isUserCreatedJob && <section className="jd-section">{renderEditableJobFields()}</section>}

        <section className="jd-section">
          <h3 className="jd-h">Opportunity description</h3>
          {isUserCreatedJob ? (
            <div className="job-stats-user-notes-fields jd-card">
              <label className="job-stats-user-notes-label" htmlFor="editable-job-description">
                Description
              </label>
              <textarea
                id="editable-job-description"
                className="job-stats-user-notes-textarea"
                value={editableDescription}
                onChange={(event) => setEditableDescription(event.target.value)}
                rows={5}
                placeholder="Add details about this role..."
              />
              <div className="job-stats-user-notes-actions">
                <button
                  type="button"
                  className="job-stats-user-notes-save-btn"
                  onClick={handleSaveUserCreatedJobDetails}
                >
                  Save description
                </button>
              </div>
            </div>
          ) : (
            <>
              {(jobDescription || !jobDescriptionIsExcerpt) && (
                <ReadMoreBlock textKey={jobDescription ?? ''}>
                  <RichTextBlock text={jobDescription} fallback="No job description available." />
                </ReadMoreBlock>
              )}
              {jobDescriptionIsExcerpt && jobSourceUrl && (
                <p className="job-stats-excerpt-note">
                  {jobDescription ? 'This is an excerpt. ' : ''}
                  <a href={jobSourceUrl} target="_blank" rel="noopener noreferrer">Read the full posting on {sourceHost || 'its site'}</a>
                </p>
              )}
              {/* The source's credit and link: several sources license their listings on condition that we name them. */}
              {jobSourceUrl && (jobSource === 'Adzuna' ? (
                // Adzuna's terms: "Jobs by Adzuna" with its logo, then the posting.
                <p className="job-stats-excerpt-note">
                  <AdzunaCredit sourceUrl={jobSourceUrl} />{' '}
                  <a href={jobSourceUrl} target="_blank" rel="noopener" title={sourceCredit?.title}>· {sourceHost}</a>
                </p>
              ) : (!jobDescriptionIsExcerpt || (sourceCredit && sourceCredit.text !== 'Employer site')) && (
                <p className="job-stats-excerpt-note">
                  Source:{' '}
                  <a href={jobSourceUrl} target="_blank" rel="noopener" title={sourceCredit?.title}>
                    {sourceCredit && sourceCredit.text !== 'Employer site' ? `${sourceCredit.text} · ` : ''}{sourceHost}
                  </a>
                </p>
              ))}
            </>
          )}
        </section>

        <section id="stats-section-impact" className="jd-section">
          <div className="jd-section__head">
            <h3 className="jd-h">Impact summary</h3>
            <ScoreMatrixLink companyName={companyName} score="impact" scored={Number.isFinite(impactScore)}><SectionScoreBadge label="Impact" score={impactScore} /></ScoreMatrixLink>
          </div>
          <CitedSummary foldLong text={impactSummary} fallback="No impact summary available yet." sources={citationSources} employerName={companyName} evaluatedAt={aiEvaluatedAt} />
        </section>

        <section id="stats-section-qol" className="jd-section">
          <div className="jd-section__head">
            <h3 className="jd-h">Quality of life summary</h3>
            <ScoreMatrixLink companyName={companyName} score="qualityOfLife" scored={Number.isFinite(qualityOfLifeScore)}><SectionScoreBadge label="QoL" score={qualityOfLifeScore} /></ScoreMatrixLink>
          </div>
          <CitedSummary text={qualityOfLifeSummary} fallback="No quality of life summary available yet." sources={citationSources} employerName={companyName} evaluatedAt={aiEvaluatedAt} />
        </section>

        <section id="stats-section-audit" className="jd-section">
          <div className="jd-section__head">
            <h3 className="jd-h" title={ORG_HEALTH_DEFINITION}>{ORG_HEALTH} summary</h3>
            <ScoreMatrixLink companyName={companyName} score="audit" scored={Number.isFinite(auditScore)}><SectionScoreBadge label={ORG_HEALTH} score={auditScore} /></ScoreMatrixLink>
          </div>
          <CitedSummary text={fullAuditText} fallback={`No ${ORG_HEALTH} summary available yet.`} sources={citationSources} employerName={companyName} evaluatedAt={aiEvaluatedAt} />
        </section>

        <section className="jd-section">
          <h3 className="jd-h">Company notes</h3>
          <div className="jd-card">
            <div className="job-stats-status-meta-row">
              <div>
                <label className="job-stats-user-notes-label" htmlFor="job-status-select">
                  Current status
                </label>
                <select
                  id="job-status-select"
                  className="job-stats-status-select"
                  value={selectedJobStatus}
                  onChange={(event) => handleJobStatusChange(event.target.value as JobStatus)}
                >
                  <option value="none">none</option>
                  <option value="applied">applied</option>
                  <option value="interviewing">interviewing</option>
                  <option value="accepted">accepted</option>
                  <option value="rejected">rejected</option>
                </select>
              </div>
              <div>
                <label className="job-stats-user-notes-label" htmlFor="company-user-notes-score">
                  Company score (0-100)
                </label>
                <input
                  id="company-user-notes-score"
                  type="number"
                  min={0}
                  max={100}
                  className="job-stats-user-notes-score-input"
                  value={companyScoreText}
                  onChange={(e) => { companyNotesDirtyRef.current = true; setCompanyScoreText(e.target.value); }}
                  placeholder="—"
                />
              </div>
            </div>
            <div className="job-stats-status-history">
              <div className="job-stats-status-history__label">History</div>
              {jobStatusHistory.length > 0 ? (
                <ul className="job-stats-status-history__list">
                  {jobStatusHistory.slice().reverse().map((entry) => (
                    <li key={`${entry.changedAt}-${entry.beforeStatus}-${entry.afterStatus}`} className="job-stats-status-history__item">
                      <span className="job-stats-status-history__time">{entry.changedAt}</span>
                      <span className="job-stats-status-history__change">
                        {entry.beforeStatus} → {entry.afterStatus}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="job-stats-status-history__empty">No status changes yet.</p>
              )}
            </div>
            <div className="job-stats-user-notes-fields">
              <div className="job-stats-company-tags" ref={companyTagDropdownRef}>
                <span className="job-stats-user-notes-label">Company tags</span>
                <button
                  type="button"
                  className="job-stats-company-tags__toggle"
                  onClick={() => setIsCompanyTagDropdownOpen((value) => !value)}
                  aria-expanded={isCompanyTagDropdownOpen}
                  aria-haspopup="menu"
                >
                  {selectedCompanyTagColors.length > 0
                    ? `Tags selected: ${selectedCompanyTagColors.length}`
                    : 'Choose color tags'}
                </button>

                {selectedCompanyTagColors.length > 0 && (
                  <div className="job-stats-company-tags__chips" aria-live="polite">
                    {selectedCompanyTagColors.map((color) => (
                      <span key={color} className={`job-stats-company-tags__chip job-stats-company-tags__chip--${color}`}>
                        {color}
                      </span>
                    ))}
                  </div>
                )}

                {isCompanyTagDropdownOpen && (
                  <div className="job-stats-company-tags__menu" role="menu" aria-label="Company color tags">
                    {COMPANY_TAG_COLOR_OPTIONS.map((option) => (
                      <label key={option.color} className="job-stats-company-tags__option">
                        <input
                          type="checkbox"
                          checked={selectedCompanyTagColors.includes(option.color)}
                          onChange={() => toggleCompanyTagColor(option.color)}
                        />
                        <span className={`job-stats-company-tags__swatch job-stats-company-tags__swatch--${option.color}`} aria-hidden="true" />
                        <span>{option.label}</span>
                      </label>
                    ))}
                  </div>
                )}
              </div>

              <label className="job-stats-user-notes-label" htmlFor="company-user-notes-text">
                Company notes
              </label>
              <textarea
                id="company-user-notes-text"
                className="job-stats-user-notes-textarea"
                value={companyNotesText}
                onChange={(e) => { companyNotesDirtyRef.current = true; setCompanyNotesText(e.target.value); }}
                placeholder="Add your notes about this company..."
                rows={4}
              />
              {(companyUserNote?.notes || companyUserNote?.userScore != null) && (
                <div className="job-stats-user-notes-actions">
                  <button
                    type="button"
                    className="job-stats-user-notes-clear-btn"
                    onClick={handleClearCompanyNotes}
                  >
                    Clear
                  </button>
                </div>
              )}
            </div>
          </div>
        </section>
        <p className="jd-disclaimer">{SCORING_DISCLAIMER}</p>
      </div>
    </SlideOver>
  );
};

export default JobTileStatsPopover;
