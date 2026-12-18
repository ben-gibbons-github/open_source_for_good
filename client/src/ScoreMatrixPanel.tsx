import { lazy, Suspense, useEffect, useState } from 'react'
import SlideOver from './SlideOver'
import {
  fetchEmployerScorecardMatrix,
  type EmployerScorecardMatrix,
  type RubricPayload,
  type ScorecardScoreName,
} from './employerScorecard'
import type { ScoreMatrixRoute } from './scoreMatrixRoute'
import './ScoreMatrixPanel.css'

// The medal tray is saved in legacy/MedalViewer.tsx and built only with VITE_MEDAL_VIEWER=1 (the owner, 2026-11-07). The condition below is a
// constant at build time, so a normal build drops the import, the file and its CSS.
const MEDAL_VIEWER = import.meta.env.VITE_MEDAL_VIEWER === '1'
const MedalViewerLazy = MEDAL_VIEWER ? lazy(() => import('./legacy/MedalViewer')) : null
const MedalTabsLazy = MEDAL_VIEWER ? lazy(() => import('./legacy/MedalViewer').then((m) => ({ default: m.MedalTabs }))) : null

const TITLES: Record<ScorecardScoreName, string> = { impact: 'Impact', qualityOfLife: 'Quality of life', audit: 'Organisation health' }

// Scores as whole numbers: a decimal would claim more precision than the scorecard has.
const whole = (value: number) => Math.round(value).toString()

/** The rubric's three grades (key on the reply, label on the page) and the score tab each one matches. */
const RUBRIC_ROWS: Array<{ score: ScorecardScoreName; key: 'impact' | 'qualityOfLife' | 'orgHealth'; label: string }> = [
  { score: 'impact', key: 'impact', label: 'Impact' },
  { score: 'qualityOfLife', key: 'qualityOfLife', label: 'Quality of life' },
  { score: 'audit', key: 'orgHealth', label: 'Organisation health' },
]

const clampGrade = (value: number) => Math.min(100, Math.max(0, value))

/** A rubric-graded employer's view: three grades out of 100 (the tab's row highlighted), the overall, . */
function RubricBody({ rubric, employerName, score }: { rubric: RubricPayload; employerName: string; score: ScorecardScoreName }) {
  return (
    <div className="score-matrix rubric">
      <section className="rubric__grades" aria-label={`Rubric grades for ${employerName}`}>
        {RUBRIC_ROWS.map((row) => {
          const value = clampGrade(rubric[row.key])
          return (
            <div key={row.key} className={`rubric__row${row.score === score ? ' rubric__row--active' : ''}`}>
              <div className="rubric__row-head">
                <span className="rubric__label">{row.label}</span>
                <strong className="rubric__value">{whole(value)} <span className="rubric__of">/ 100</span></strong>
              </div>
              <div className="rubric__bar" role="meter" aria-label={row.label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)}>
                <span style={{ width: `${value}%` }} />
              </div>
            </div>
          )
        })}
        <div className="rubric__overall">
          <span className="rubric__label">Overall</span>
          <strong className="rubric__value">{whole(clampGrade(rubric.overall))} <span className="rubric__of">/ 100</span></strong>
        </div>
      </section>
      <p className="rubric__note">Grades come from the employer's summaries, scored by a fixed rubric.</p>
    </div>
  )
}

/**
 * An employer's rubric grades in a tray over the app (its own address: scoreMatrixRoute.ts): the three grades and the overall. No justification
 * of the scores is shown or sent (the owner, 2026-11-07).
 */
export function ScoreMatrixOverlay({ route, onClose, onSwitch }: {
  route: ScoreMatrixRoute | null
  onClose: () => void
  onSwitch: (score: ScorecardScoreName) => void
}) {
  const [data, setData] = useState<{ name: string; response: EmployerScorecardMatrix } | null>(null)
  const name = route?.employerName ?? ''

  useEffect(() => {
    if (!name) return
    let current = true
    fetchEmployerScorecardMatrix(name).then((response) => { if (current) setData({ name, response }) })
    return () => { current = false }
  }, [name])

  const score = route?.score ?? 'impact'
  const response = data?.name === name ? data.response : null
  const employerName = response?.employerName ?? name
  const rubric = response?.rubric ?? null
  const title = rubric ? 'Rubric grade' : MEDAL_VIEWER ? `${TITLES[score]} scorecard` : 'Scores'

  return (
    <SlideOver
      isOpen={route !== null}
      onClose={onClose}
      ariaLabel={`${title} for ${employerName}`}
      className="score-matrix-panel"
      header={(close) => (
        <div className="score-matrix__header">
          <div className="score-matrix__topbar">
            <div className="score-matrix__titles">
              <h1>{title}</h1>
              <p>{employerName}</p>
              {rubric && <p className="rubric__version">Rubric v{rubric.version}</p>}
            </div>
            <button type="button" className="site-page__close" onClick={close} aria-label="Close">×</button>
          </div>
          {!rubric && MedalTabsLazy && <Suspense fallback={null}><MedalTabsLazy score={score} response={response} onSwitch={onSwitch} /></Suspense>}
        </div>
      )}
    >
      {!response && <p className="score-matrix__empty">Loading…</p>}
      {response && rubric && <RubricBody rubric={rubric} employerName={employerName} score={score} />}
      {response && !rubric && MedalViewerLazy && <Suspense fallback={<p className="score-matrix__empty">Loading…</p>}><MedalViewerLazy score={score} response={response} employerName={employerName} /></Suspense>}
      {response && !rubric && !MedalViewerLazy && <p className="score-matrix__empty">{employerName} has no rubric grade yet.</p>}
    </SlideOver>
  )
}
