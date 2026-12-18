/**
 * SAVED, NOT BUILT (the owner, 2026-11-07: "remove all of the code from the client that shows the medal viewer; put it under a compile out
 * toggle so we can still save it somewhere"). The medal-based scorecard tray: every question with every answer it could have had, what each
 * earns, the sum, the rules. ScoreMatrixPanel.tsx imports it only when `VITE_MEDAL_VIEWER=1` is set at build time (the import is behind a
 * constant condition, so a normal build drops this file, its CSS and scoreMatrixOrder.ts from the bundle). The server sends the data it needs
 * only when MEDAL_VIEWER=1 is set in its environment (ioOnEmployerScorecard.ts). Turn both on together to bring it back.
 */
import { scorerLabel } from '../scorerLabel'
import AiProvenance from '../AiProvenance'
import SourceLinks, { CitationsDrawer, SourceList } from '../SourceLinks'
import {
  type EmployerScorecardMatrix,
  type ScorecardMatrix,
  type ScorecardMatrixRow,
  type ScorecardScoreName,
  type ScoredWith,
} from '../employerScorecard'
import { pointsTone, signedPoints } from '../scorePoints'
import { ORG_HEALTH } from '../scoreNames'
import { orderMedalRows } from './scoreMatrixOrder'
import Icon from '../Icon'
import { openReport } from '../ReportDialog'
import './MedalViewer.css'


/** A value that is the starting or ordinary answer (nothing found, unknown, or the Baseline): the research has nothing behind it to cite. */
const DEFAULT_VALUES = new Set(['unknown', 'none_found', 'none', 'not_shown', 'none_shown', 'n/a', 'no_issue'])
const defaultValue = (option: { medal?: number; reference?: boolean; value: string }) =>
  option.medal === 0 || option.reference === true || DEFAULT_VALUES.has(option.value)

const TITLES: Record<ScorecardScoreName, string> = { impact: 'Impact', qualityOfLife: 'Quality of life', audit: ORG_HEALTH }
const ORDER: ScorecardScoreName[] = ['impact', 'qualityOfLife', 'audit']

// Scores as whole numbers: a decimal would claim more precision than the scorecard has.
const whole = (value: number) => Math.round(value).toString()

/**
 * How far a question can move the score: the scores its answers would give, this one's included (a question whose
 * answers can't change alone, overall sentiment, by what they'd earn).
 */
function swing(row: ScorecardMatrixRow, final: number): number {
  const scores = row.options.flatMap((option) => (option.score === undefined ? [] : [option.score]))
  if (scores.length === 0) {
    const points = row.options.map((option) => option.points)
    return Math.max(...points) - Math.min(...points)
  }
  return Math.max(final, ...scores) - Math.min(final, ...scores)
}

/** A rating or share whose every value scores the same: only whether one was found counts. */
function onlyFoundCounts(row: ScorecardMatrixRow): boolean {
  if (row.kind !== 'number') return false
  const [notFound, ...values] = row.options
  const points = values.map((option) => option.points)
  return values.length > 1 && Math.max(...points) - Math.min(...points) < 0.1 && Math.abs(notFound.points - points[0]) >= 0.5
}

/**
 * Not relevant to this score (the owner's ask, 2026-10-10: show every medal, marking those that don't count): a question not
 * asked of this kind of employer, or one no answer of which moves the score and that earns nothing here.
 */
function notRelevant(row: ScorecardMatrixRow, final: number): boolean {
  return row.relevant === false || (swing(row, final) < 0.05 && row.points < 0.05)
}

/** N2: the number a numeric medal's answer holds (dev builds show it beside the chosen level); undefined for every other question. */
function QuestionRow({ row, employerName, final, figure }: { row: ScorecardMatrixRow; employerName: string; final: number; figure?: number | null }) {
  const list = row.kind === 'list'
  const muted = notRelevant(row, final)
  return (
    <article className={`score-matrix__row${muted ? ' score-matrix__row--not-relevant' : ''}`}>
      <header className="score-matrix__row-head">
        {/* The category's name alone: its subtext (the question as the AI was asked it) was removed at the owner's request. */}
        <div>
          <h3>
            {row.label}
            {muted && (
              <span
                className="score-matrix__not-relevant"
                title={row.relevant === false ? `Not asked of ${employerName}'s kind of employer` : `No answer here changes ${employerName}'s score`}
              >
                Not relevant
              </span>
            )}
          </h3>
        </div>
        <span className={`score-matrix__points score-matrix__points--${pointsTone(row.points)}`} title={`What ${employerName}'s answer earns`}>
          {signedPoints(row.points)}
        </span>
      </header>
      {row.note && <p className="score-matrix__note">{row.note}</p>}
      {onlyFoundCounts(row) && <p className="score-matrix__note">Every value scores the same here: only whether one was found moves the score.</p>}
      <table className="score-matrix__options">
        <thead>
          <tr>
            <th scope="col">{list ? 'Item' : 'Answer'}</th>
            <th scope="col">{list ? 'Earns' : 'Points'}</th>
            <th scope="col">{list ? 'Score if changed' : 'Score'}</th>
          </tr>
        </thead>
        <tbody>
          {row.options.map((option) => {
            // A list item is an achievement: earned when found (praise, recognitions), or when reviews don't bring it up.
            const earned = list && (option.earnsWhen === 'absent' ? !option.chosen : option.chosen)
            const highlighted = list ? earned : option.chosen
            return (
              <tr key={option.value} className={highlighted ? 'score-matrix__option--chosen' : undefined}>
                <td>
                  <span className={`score-matrix__option-name${option.badge ? ' score-matrix__area-badge' : option.medal === undefined ? '' : ` score-matrix__medal score-matrix__medal--${option.medal}`}`}>{option.name}</span>
                  {highlighted && <span className="score-matrix__badge">{list ? 'Earned' : employerName}</span>}
                  {option.reference && <span className="score-matrix__ordinary">ordinary</span>}
                  {option.detail && <span className="score-matrix__option-detail">{option.detail}</span>}
                  {option.threshold && <span className="score-matrix__option-threshold">Takes: {option.threshold}</span>}
                  {highlighted && option.fact && <span className="score-matrix__option-fact">Found: {option.fact}</span>}
                  {highlighted && figure !== undefined && import.meta.env.DEV && (
                    <span className="score-matrix__option-number" title="The number beside this medal (dev build only)">
                      Number: {figure === null ? 'null' : figure.toLocaleString('en-US')}
                    </span>
                  )}
                  {highlighted && (option.sources && option.sources.length > 0
                    ? <CitationsDrawer sources={option.sources} />
                    : <span className="citations__none" title={defaultValue(option) ? 'This is the starting or ordinary value: nothing in the research backs it, so there is nothing to cite.' : 'The research did not record a source for this answer.'}>
                      {defaultValue(option) ? 'No citation for default value' : 'No citation recorded'}
                    </span>)}
                  {highlighted && option.checked && <span className="checked-note">{option.checked}</span>}
                </td>
                <td className={`score-matrix__points--${pointsTone(option.points)}`}>
                  {signedPoints(option.points)}
                  {option.earnsWhen === 'found' && <span className="score-matrix__earns-when">when found</span>}
                </td>
                <td className="score-matrix__score">
                  {option.score === undefined ? '–' : !list ? whole(option.score) : `${whole(option.score)} ${earned ? 'without' : 'if earned'}`}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </article>
  )
}

/**
 * What scored this employer (the owner's ask, 2026-10-10: "debug info in the medals view showing which pipeline it was scored
 * with, what weights, and when"): the answer's pipeline, writer and date, the scoring's pipeline and weights.
 */
function ScoringDetails({ score, scoredWith }: { score: ScorecardScoreName; scoredWith: ScoredWith }) {
  const fixed = (value: number, digits = 2) => (Math.round(value * 10 ** digits) / 10 ** digits).toString()
  const writer = scoredWith.answeredBy?.startsWith('claude-hand') ? `by ${scorerLabel(scoredWith.answeredBy)}, from the evidence` : scoredWith.answeredBy ? `by ${scorerLabel(scoredWith.answeredBy)}` : ''
  const layer = scoredWith.layer?.[score]
  return (
    <details className="score-matrix__debug">
      <summary>Scoring details</summary>
      <dl>
        <div><dt>Answer</dt><dd>{[writer, scoredWith.answerPipeline && `pipeline ${scoredWith.answerPipeline}`, scoredWith.answeredAt && `on ${scoredWith.answeredAt}`].filter(Boolean).join(', ') || 'Unknown'}</dd></div>
        {scoredWith.appliedAt && <div><dt>Applied</dt><dd>{scoredWith.appliedAt}</dd></div>}
        {(scoredWith.storedPipelineVersion !== undefined || scoredWith.storedWeightsVersion !== undefined) && (
          <div>
            <dt>Versions</dt>
            <dd>
              {[['pipeline', scoredWith.storedPipelineVersion, scoredWith.currentPipelineVersion], ['weights', scoredWith.storedWeightsVersion, scoredWith.currentWeightsVersion]]
                .map(([name, stored, now]) => `${name} ${stored || 'unstamped'}${now && stored !== now ? ` (current ${now})` : ''}`).join(' · ')}
            </dd>
          </div>
        )}
        <div>
          <dt>Legal double check</dt>
          <dd>
            {scoredWith.legalCheckAt
              ? `${scoredWith.legalCheckCurrent ? 'checked' : 'checked, but before the latest score'} ${scoredWith.legalCheckAt} · evidence scored ${scoredWith.evidenceScoredAt ?? 'unknown'} · ${scoredWith.negativesAttributed ?? 0} negative statement${scoredWith.negativesAttributed === 1 ? '' : 's'} attributed to sources · worst: ${scoredWith.worstNegativeSeverity || 'none'}`
              : `not checked · evidence scored ${scoredWith.evidenceScoredAt ?? 'unknown'}`}
          </dd>
        </div>
        <div>
          <dt>Scored with</dt>
          <dd>{[scoredWith.scoringPipeline && `pipeline ${scoredWith.scoringPipeline}`, `scorecard ${scoredWith.scorecardVersion}`, `prompt ${scoredWith.promptVersion}`].filter(Boolean).join(' · ')}{scoredWith.handAnswers ? ' · hand-read answers merged' : ''}</dd>
        </div>
        {scoredWith.weights && (
          <div>
            <dt>Weights</dt>
            <dd>
              Overall = (Org Health × {fixed(scoredWith.weights.audit)} + Quality of life × {fixed(scoredWith.weights.qualityOfLife)} + Impact × {fixed(scoredWith.weights.impact)})
              {' '}/ {fixed(scoredWith.weights.audit + scoredWith.weights.qualityOfLife + scoredWith.weights.impact)}
              {scoredWith.impactCarries ? `, plus the type's and care cell's points (carried in Impact × ${fixed(scoredWith.impactCarries)})` : ''}
              {scoredWith.sliderFactors ? `; a slider at 1 counts Org Health × ${fixed(scoredWith.sliderFactors.audit)}, Quality of life × ${fixed(scoredWith.sliderFactors.qualityOfLife)}, Impact × ${fixed(scoredWith.sliderFactors.impact)}` : ''}
            </dd>
          </div>
        )}
        {layer && <div><dt>This score</dt><dd>{fixed(layer.intercept)} + {fixed(layer.scale, 3)} × the scorecard's own score + its answers' fitted points</dd></div>}
        {typeof scoredWith.overall === 'number' && <div><dt>Overall</dt><dd>{fixed(scoredWith.overall, 1)}</dd></div>}
      </dl>
    </details>
  )
}

export function MatrixBody({ score, matrix, employerName, limited, evaluatedAt, scoredWith }: {
  score: ScorecardScoreName
  matrix: ScorecardMatrix
  employerName: string
  limited: boolean
  evaluatedAt?: string
  scoredWith?: ScoredWith
}) {
  const answered = matrix.answers.reduce((sum, step) => sum + step.points, 0)
  // Area of Impact's badges (scorecard v10); v11's Impact has medals only.
  const hasBadges = matrix.rows.some((row) => row.options.some((option) => option.badge))
  // Every question, the highest points first (the owner, 2026-10-25: "we show the highest impact medals at the top of the medal
  // view"; scoreMatrixOrder.ts, the same rule as the server's MedalOrder.ts): earned medals before the Baseline, findings last.
  // A "not relevant" question stays in its place, marked.
  const rows = orderMedalRows(matrix.rows)
  return (
    <div className="score-matrix">
      <section className="score-matrix__summary" aria-label="How the score adds up">
        <dl className="score-matrix__sum">
          <div><dt>Starting score</dt><dd>0</dd></div>
          {matrix.base >= 0.05 && (
            <div>
              <dt title="What every employer starts with: the lift, and the pull toward the middle when little is known">Foundation points</dt>
              <dd className="score-matrix__points--up">{signedPoints(matrix.base)}</dd>
            </div>
          )}
          <div><dt>{employerName}'s answers</dt><dd className={`score-matrix__points--${pointsTone(answered)}`}>{signedPoints(answered)}</dd></div>
          {matrix.added.map((step) => (
            <div key={step.label}><dt>{step.label}</dt><dd className={`score-matrix__points--${pointsTone(step.points)}`}>{signedPoints(step.points)}</dd></div>
          ))}
          <div className="score-matrix__sum-total"><dt>{TITLES[score]} score{limited ? ' (limited information)' : ''}</dt><dd>{whole(matrix.final)}</dd></div>
          {matrix.medals && matrix.medals.max > 0 && (
            <div className="score-matrix__medals">
              <dt title="Each level above Baseline is a medal: Bronze 1, Silver 2, Gold 3, Platinum 4, Titanium 5, Diamond 6">Medals earned</dt>
              <dd>
                {matrix.medals.earned} of {matrix.medals.max}
                {matrix.medals.uncovered > 0 && <span className="score-matrix__medals-note"> · {matrix.medals.uncovered} not covered</span>}
              </dd>
            </div>
          )}
        </dl>
        <SourceList sources={matrix.sources} />
      </section>

      <aside className="score-matrix__disclaimer" aria-label="About these scores">
        <h2><Icon name="auto_awesome" /> Algorithmic Public Search Index</h2>
        <p>
          This evaluation of {employerName} is generated by an automated pipeline: a search index gathers publicly accessible
          web pages, court dockets and corporate filings, and an AI model sorts what they report into standardized categories
          under fixed, published rules. Every finding links to its public source.
        </p>
        <p>
          <strong>AI can make mistakes.</strong> It can misread a source, miss something important, rely on outdated
          information or confuse organisations with similar names.
        </p>
        <p>
          The score is an algorithmic, analytical evaluation, not a statement of fact, and isn't financial, legal or career
          advice. Check the linked sources before relying on any finding.
        </p>
        <p>
          Something wrong?{' '}
          <a
            href="/contact"
            onClick={(event) => {
              event.preventDefault()
              openReport({ kind: 'employer', targetKey: employerName, targetLabel: employerName })
            }}
          >
            Report an error
          </a>
          .
        </p>
      </aside>

      <section aria-label="Questions">
        <h2 className="score-matrix__h2">Questions</h2>
        <p className="score-matrix__legend">
          Each question starts at its <em>Baseline</em> (+0), and every level above it is a medal: Bronze, Silver, Gold,
          Platinum, Titanium (and, for a counted climate or nature figure, Diamond; those go in half-steps, Silver 1 and Silver 2).{hasBadges && ' Area of Impact is a badge instead: an ordinary business is its Baseline, and work in a positive area (health, education, the environment...) earns its badge.'}{' '}
          {employerName}'s answer is highlighted.{' '}
          <strong>Points</strong> are what a level earns, its share of the score it would give;{' '}
          <strong>Score</strong> is what {employerName} would score at that level instead.{' '}
          Questions are listed by what {employerName}'s answer earns, most first; one that doesn't change this score, or isn't asked
          of this kind of employer, is marked <em>Not relevant</em>.
        </p>
        {rows.map((row) => (
          <QuestionRow key={row.key} row={row} employerName={employerName} final={matrix.final}
            figure={scoredWith?.medalNumbers && row.key in scoredWith.medalNumbers ? scoredWith.medalNumbers[row.key as keyof ScoredWith['medalNumbers']] : undefined} />
        ))}
      </section>

      <section aria-label="Rules">
        <h2 className="score-matrix__h2">Rules</h2>
        <h3 className="score-matrix__h3">For {employerName}</h3>
        {matrix.notes.length === 0 && <p className="score-matrix__quiet">None: the score is the starting score and what its answers earn.</p>}
        {matrix.notes.length > 0 && (
          <ul className="score-matrix__notes">
            {matrix.notes.map((note) => <li key={note}>{note}.</li>)}
          </ul>
        )}
        <h3 className="score-matrix__h3">Every rule</h3>
        <ul className="score-matrix__rules">
          {matrix.rules.map((rule) => (
            <li key={rule.label} className={rule.applied ? 'score-matrix__rule--applied' : undefined}>
              <div className="score-matrix__rule-head">
                <span className="score-matrix__rule-label">{rule.label}</span>
                {rule.applied && <span className="score-matrix__badge">Applies to {employerName}</span>}
              </div>
              <p>{rule.detail}</p>
              {rule.applied && <SourceLinks sources={rule.sources} label="Based on source" />}
            </li>
          ))}
        </ul>
      </section>

      <p className="score-matrix__neutral">
        An ordinary business run for profit is neutral, not a criticism: every answer adds to a score, and none takes
        anything away.
      </p>
      <AiProvenance employerName={employerName} evaluatedAt={evaluatedAt} />
      {scoredWith && <ScoringDetails score={score} scoredWith={scoredWith} />}
    </div>
  )
}

export const MEDAL_TITLES = TITLES
export const MEDAL_ORDER = ORDER
export const wholeNumber = whole

/** The three score tabs of the medal tray. */
export function MedalTabs({ score, response, onSwitch }: { score: ScorecardScoreName; response: EmployerScorecardMatrix | null; onSwitch: (score: ScorecardScoreName) => void }) {
  return (
    <div className="score-matrix__tabs" role="tablist" aria-label="Score">
      {ORDER.map((name) => (
        <button key={name} type="button" role="tab" aria-selected={name === score} className={`score-matrix__tab${name === score ? ' score-matrix__tab--active' : ''}`} onClick={() => onSwitch(name)}>
          {TITLES[name]}
          {response?.matrix && <strong>{whole(response.matrix[name].final)}</strong>}
        </button>
      ))}
    </div>
  )
}

/** The medal tray's body for one score (or its empty message). */
export default function MedalViewer({ score, response, employerName }: { score: ScorecardScoreName; response: EmployerScorecardMatrix; employerName: string }) {
  const matrix = response.matrix?.[score]
  const limited = score !== 'impact' && Boolean(response.limited?.[score])
  if (!matrix) return <p className="score-matrix__empty">{response.error ?? `${employerName} was scored before the scorecard, or hasn't been scored yet: there are no questions to show.`}</p>
  return <MatrixBody score={score} matrix={matrix} employerName={employerName} limited={limited} evaluatedAt={response.evaluatedAt} scoredWith={response.scoredWith} />
}
