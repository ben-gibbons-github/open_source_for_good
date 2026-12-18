import LocationList from './LocationList';
import React from 'react';
import { EMPLOYER_IMPACT_CATEGORY_LABELS, EMPLOYER_IMPACT_CATEGORY_SYMBOLS, type EmployerImpactCategory } from './EmployerImpactCategory';
import type { CompanyTagColor } from './ClientSaveLoad';
import Icon from './Icon';
import { getScoreTone } from './scoreTone';
import { getScoreColors } from './scoreColors';
import { citedSourcesIn, withCitations, type CitationSource } from './citationText';
import SourcesDisclosure from './SourcesDisclosure';
import { ReadMoreSummary } from './ReadMore';
import AiProvenance, { SummaryFoot } from './AiProvenance';
import { formatPayRange, payRangeTitle, type EmployerPayRange } from './payRange';
import { ORG_HEALTH, ORG_HEALTH_DEFINITION } from './scoreNames';
import ScoreMatrixLink from './ScoreMatrixLink';
import HoverTip from './HoverTip';
import type { ScorecardScoreName } from './employerScorecard';
import LiveHiddenX from './LiveHiddenX';
import ReaderGradeTag from './ReaderGradeTag';
import EmployerReviewLinks from './EmployerReviewLinks';
import { payForVisitor, useExchangeRates, usePayDisplay } from './currency';
import EmployerTileMenu from './EmployerTileMenu';
import { openReport } from './ReportDialog'

/** A hero summary with its sources listed under it (pointing at a source lights up the markers citing it) and the AI line. */
function CitedSummary({ summary, sources, keyPrefix, employerName, evaluatedAt }: {
  summary: string; sources?: CitationSource[]; keyPrefix: string; employerName: string; evaluatedAt?: string;
}) {
  const [highlight, setHighlight] = React.useState<number | null>(null);
  const cited = citedSourcesIn(summary, sources);
  return (
    <>
      {keyPrefix === 'impact'
        ? <ReadMoreSummary text={summary} sources={sources} highlight={highlight} keyPrefix={keyPrefix} />
        : <p>{withCitations(summary, sources, keyPrefix, highlight)}</p>}
      <SummaryFoot>
        <SourcesDisclosure sources={cited} onHighlight={setHighlight} />
        <AiProvenance employerName={employerName} evaluatedAt={evaluatedAt} />
      </SummaryFoot>
    </>
  );
}

/**
 * The "Companies" tab's card — deliberately its own component rather than a JobTile variant, since an
 * employer has none of a job's per-posting state (save/hide/notes/audit-run/status). It reuses the
 * same .jc / .jc-pill / .jc-category CSS as job cards so the two tabs read as one visual system.
 */

export interface RankedEmployerWrapper {
  employer: {
    name: string;
    locationLabel: string;
    locationIsFallback: boolean;
    hasRemoteJobs: boolean;
    jobCount: number;
    sampleJobTitles: string[];
    payRange?: EmployerPayRange;
  };
  scores: {
    impact: number;
    qualityOfLife: number;
    audit: number;
    location: number;
    /** 0-1 from the mean of its posted pay, when the search weighs salary (server SalaryScore.ts). */
    salary?: number;
  };
  totalScore: number;
  aiPayload?: {
    sources?: CitationSource[];
    /** Its pages on review sites its research found (server EmployerScorecardStore.reviewLinks). */
    reviewLinks?: Array<{ site: string; url: string }>;
    /** Dev mode only: why the live site hides this employer (server RedFlagHiding.ts). */
    liveSiteHidden?: string[];
    scoredBy?: { by: string; at?: string };
    readerGrade?: { overall: number; impact: number; org: number; qol: number; readings: number };
    evaluatedAt?: string;
    promptVersion?: string;
    audit: { hasData: boolean; score: number; redFlagScore: number; summary: string; redFlagSummary: string };
    impact: { hasData: boolean; score: number; summary: string };
    qualityOfLife: { hasData: boolean; score: number; summary: string };
  };
  employerImpactCategories: EmployerImpactCategory[];
  isEligibleForEmployerImpactBadges?: boolean;
  employerImpactBadgeEligibilityReason?: string;
}

interface EmployerTileProps {
  wrapper: RankedEmployerWrapper;
  onOpen?: (companyName: string) => void;
  variant?: 'card' | 'hero';
  companyTagColors?: CompanyTagColor[];
  isSaved?: boolean;
  onToggleSave?: (wrapper: RankedEmployerWrapper) => void;
}

const formatScore = (score: number): string => (score * 100).toFixed(0);

const EmployerTile: React.FC<EmployerTileProps> = ({ wrapper, onOpen, variant = 'card', companyTagColors = [], isSaved = false, onToggleSave }) => {
  const { employer, scores, totalScore, employerImpactCategories } = wrapper;
  const normalizedTotalScore = totalScore;
  const isHero = variant === 'hero';
  const auditSummary = wrapper.aiPayload?.audit?.summary.trim() ?? '';
  const impactSummary = wrapper.aiPayload?.impact?.summary.trim() ?? '';
  const qolSummary = wrapper.aiPayload?.qualityOfLife?.summary.trim() ?? '';

  // An AI score that hasn't been produced yet shows as a dash, not "0.0%": the payload says so when it's here,
  // and otherwise an unscored employer's score is 0.
  const aiScore = (score: number, part?: { hasData: boolean }): number | undefined => ((part ? part.hasData : score !== 0) ? score : undefined);
  const scorePills: Array<{ key: string; label: string; score: number | undefined; tooltip: string }> = [
    { key: 'impact', label: 'Impact', score: aiScore(scores.impact, wrapper.aiPayload?.impact), tooltip: 'How much positive impact this employer’s work has, as scored by AI.' },
    { key: 'qol', label: 'QoL', score: aiScore(scores.qualityOfLife, wrapper.aiPayload?.qualityOfLife), tooltip: 'Employee quality-of-life score, as scored by AI.' },
    { key: 'audit', label: ORG_HEALTH, score: aiScore(scores.audit, wrapper.aiPayload?.audit), tooltip: `${ORG_HEALTH}: ${ORG_HEALTH_DEFINITION.replace(/\.$/, '').toLowerCase()}, as scored by AI.` },
    { key: 'location', label: 'Location', score: scores.location, tooltip: 'How close this employer’s primary location is to your searched location.' },
  ];

  const categoryBadges = employerImpactCategories
    .map((category) => ({ category, symbol: EMPLOYER_IMPACT_CATEGORY_SYMBOLS[category], label: EMPLOYER_IMPACT_CATEGORY_LABELS[category] }))
    .filter((badge) => Boolean(badge.symbol && badge.label));

  const jobCountLabel = employer.jobCount === 1 ? '1 open role' : `${employer.jobCount.toLocaleString()} open roles`;
  const payRange = employer.payRange;
  const exchangeRates = useExchangeRates();
  const payDisplay = usePayDisplay();
  const payConverted = payRange ? payForVisitor(payRange.min, payRange.max, payRange.currency, payRange.period, exchangeRates, { short: false, display: payDisplay }) : null;
  const payLabel = payRange ? (
    // The owner's ask (2026-10-05): hovering an employer's pay says it is the salary range of its roles.
    <HoverTip
      className={`jc-salary jc-salary--${payRange.estimated ? 'estimate' : 'employer'} jc__employer-pay`}
      tabIndex={0}
      aria-label={`${formatPayRange(payRange)}. Salary range of roles. ${payRangeTitle(payRange)}`}
      tipClassName="hover-tip--salary"
      tip={<><strong>Salary range of roles</strong><span>{payRangeTitle(payRange)}</span>{typeof wrapper.scores?.salary === 'number' && <span>Salary score {Math.round(wrapper.scores.salary * 100)}/100, from the mean of its posted pay</span>}</>}
    >
      {formatPayRange(payRange)}{payConverted && ` (${payConverted})`}
    </HoverTip>
  ) : null;
  const companyTagLabels: Record<CompanyTagColor, string> = {
    red: 'Red', orange: 'Orange', yellow: 'Yellow', green: 'Green', blue: 'Blue', purple: 'Purple',
  };

  const handleClick = () => onOpen?.(employer.name);
  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onOpen?.(employer.name);
    }
  };

  return (
    <div
      className={`jc jc--${variant} jc--employer`}
      onClick={isHero ? undefined : handleClick}
      role={isHero ? undefined : 'button'}
      tabIndex={isHero ? undefined : 0}
      onKeyDown={isHero ? undefined : handleKeyDown}
      aria-label={isHero ? `${employer.name} employer summary` : `Open jobs at ${employer.name}`}
    >
      <LiveHiddenX reasons={wrapper.aiPayload?.liveSiteHidden} />
      <ReaderGradeTag grade={wrapper.aiPayload?.readerGrade} always />
      {isHero ? (
        <>
          <div className="jc__hero-top">
            <div className="jc__employer-icon" aria-hidden="true"><Icon name="domain" /></div>
            <div className="jc__hero-main">
              <h2 className="jc__title">{employer.name}</h2>
              <p className="jc__hero-meta jc__employer-location" title={employer.locationLabel || 'Location unavailable'}>
                <LocationList text={employer.locationLabel || 'Location unavailable'} />
                {employer.locationIsFallback && ' (est.)'}
                {employer.hasRemoteJobs && ' (remote)'}
              </p>
              {payLabel && <p className="jc__hero-meta">{payLabel}</p>}
              <EmployerReviewLinks companyName={employer.name} found={wrapper.aiPayload?.reviewLinks} className="jd-review-links--hero" />
            </div>
            <div className="jc__hero-actions">
              <button type="button" className="jc-btn" onClick={(event) => { event.stopPropagation(); onToggleSave?.(wrapper); }} aria-pressed={isSaved}>
                <Icon name={isSaved ? 'bookmark' : 'bookmark_border'} filled={isSaved} />
                {isSaved ? 'Saved' : 'Save'}
              </button>
              <button
                type="button"
                className="jc-btn"
                onClick={(event) => {
                  event.stopPropagation();
                  void navigator.clipboard?.writeText(window.location.href);
                }}
              >
                <Icon name="share" />
                Share
              </button>
              <button
                type="button"
                className="jc-btn"
                onClick={(event) => { event.stopPropagation(); openReport({ kind: 'employer', targetKey: employer.name, targetLabel: employer.name }); }}
                title="Report wrong information about this employer"
              >
                <Icon name="flag" />
                Report
              </button>
            </div>
          </div>
          <div className="jc__employer-insights">
            {([
              { key: 'audit', score: 'audit', label: ORG_HEALTH, icon: 'policy', summary: auditSummary },
              { key: 'impact', score: 'impact', label: 'Impact', icon: 'volunteer_activism', summary: impactSummary },
              { key: 'qol', score: 'qualityOfLife', label: 'Quality of Life', icon: 'sentiment_satisfied', summary: qolSummary },
            ] satisfies Array<{ key: string; score: ScorecardScoreName; label: string; icon: string; summary: string }>).map(({ key, score, label, icon, summary }) => {
              const scorePill = scorePills.find((pill) => pill.key === key);
              return (
                <section key={key} className={`jc__employer-insight${key === 'audit' ? ' jc__employer-insight--audit' : ''}`}>
                  <div className="jc__employer-insight-head">
                    <h3 title={key === 'audit' ? ORG_HEALTH_DEFINITION : undefined}><Icon name={icon} /> {label}</h3>
                    {scorePill && (
                      <ScoreMatrixLink companyName={employer.name} score={score} scored={scorePill.score !== undefined}>
                        <span className={`jc-pill jc-pill--${getScoreTone(scorePill.score)}`} style={getScoreColors(scorePill.score)}>
                          <span className="jc-pill__label">{scorePill.label}</span>
                          <span className="jc-pill__value">{scorePill.score !== undefined ? `${formatScore(scorePill.score)}%` : '-'}</span>
                        </span>
                      </ScoreMatrixLink>
                    )}
                  </div>
                  {summary && <CitedSummary summary={summary} sources={wrapper.aiPayload?.sources} keyPrefix={key} employerName={employer.name}
                    evaluatedAt={wrapper.aiPayload?.evaluatedAt} />}
                </section>
              );
            })}
          </div>
          <div className="jc__employer-tags" aria-label="Employer tags">
            {Boolean(wrapper.aiPayload?.liveSiteHidden?.length) && (
              <span className="job-company-tag job-company-tag--red" title={`Hidden on the live site: ${wrapper.aiPayload?.liveSiteHidden?.join('; ')}`}>
                hidden on live site
              </span>
            )}
            {companyTagColors.map((color) => (
              <span key={color} className={`job-company-tag job-company-tag--${color}`}>{companyTagLabels[color]}</span>
            ))}
            {categoryBadges.map(({ category, symbol, label }) => (
              <HoverTip key={category} className={`jc-category jc-category--${symbol.tone}`} tabIndex={0} aria-label={label} tip={label}>
                <Icon name={symbol.symbol} />
              </HoverTip>
            ))}
          </div>
        </>
      ) : (
        <>
      <div className="jc__head">
        <h2 className="jc__title">{employer.name}</h2>
        <div className="jc__actions">
          {onToggleSave ? (
            <button
              type="button"
              className={`jc__icon-btn${isSaved ? ' jc__icon-btn--saved' : ''}`}
              onClick={(event) => { event.stopPropagation(); onToggleSave(wrapper); }}
              title={isSaved ? 'Remove saved employer' : 'Save employer'}
              aria-label={isSaved ? 'Remove saved employer' : 'Save employer'}
              aria-pressed={isSaved}
            >
              <Icon name={isSaved ? 'bookmark' : 'bookmark_border'} filled={isSaved} />
            </button>
          ) : (
            <span className="jc__icon-btn" aria-hidden="true"><Icon name="domain" /></span>
          )}
          <EmployerTileMenu employerName={employer.name} />
        </div>
      </div>

      <p className="jc__company">
        <strong>{jobCountLabel}</strong>
        {payLabel && (
          <>
            <span className="jc__dot" aria-hidden="true" />
            {payLabel}
          </>
        )}
        {(employer.locationLabel || employer.hasRemoteJobs) && (
          <>
            <span className="jc__dot" aria-hidden="true" />
            <span className="jc__employer-location" title={employer.locationLabel}>
              <LocationList text={employer.locationLabel} />
              {employer.locationIsFallback && ' (est.)'}
              {employer.hasRemoteJobs && ' (remote)'}
            </span>
          </>
        )}
      </p>

      <div className="jc__body">
        {/* The Impact summary when there is one (2026-10-20, the owner's ask), else the audit summary. The AI line is left
            off list cards to keep them quiet; the employer page carries it under each summary. */}
        {wrapper.aiPayload?.impact?.hasData && impactSummary ? (
          <p className="jc__description">{withCitations(impactSummary, wrapper.aiPayload?.sources, 'card')}</p>
        ) : wrapper.aiPayload?.audit.hasData && auditSummary ? (
          <p className="jc__description">{withCitations(auditSummary, wrapper.aiPayload?.sources, 'card')}</p>
        ) : employer.sampleJobTitles.length > 0 ? (
          <p className="jc__description">{employer.sampleJobTitles.join(' • ')}</p>
        ) : null}
      </div>

      <div className="jc__footer">
        <div className="jc__scores-header">
          <span className="jc__scores-label">Employer Scores:</span>
          <span className="jc__total">Total: <strong>{formatScore(normalizedTotalScore)}%</strong></span>
        </div>
        <div className="jc__pills">
          {scorePills.map(({ key, label, score, tooltip }) => (
            <span key={key} className={`jc-pill jc-pill--${getScoreTone(score)}`} style={getScoreColors(score)} title={tooltip}>
              <span className="jc-pill__label">{label}</span>
              <span className="jc-pill__value">{score !== undefined ? `${formatScore(score)}%` : '-'}</span>
            </span>
          ))}
        </div>
        <div className="jc__meta">
          <span className="jc__posted">{jobCountLabel}</span>
          <div className="jc__meta-right">
            {categoryBadges.length > 0 && (
              <div className="jc__categories" aria-label="Employer impact categories">
                {categoryBadges.map(({ category, symbol, label }) => (
                  <HoverTip key={category} className={`jc-category jc-category--${symbol.tone}`} tabIndex={0} aria-label={label} tip={label}>
                    <Icon name={symbol.symbol} />
                  </HoverTip>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
        </>
      )}
    </div>
  );
};

export default EmployerTile;
