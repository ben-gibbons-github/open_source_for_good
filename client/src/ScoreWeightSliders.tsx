import PriorityBubbles from './PriorityBubbles'
import './ScoreWeightSliders.css'
import { DEFAULT_SCORE_WEIGHTS } from './scoreWeightDefaults'

export interface ScoreWeights {
  resume: number
  impact: number
  fresh: number
  audit: number
  qualityOfLife: number
}

interface ScoreWeightSlidersProps {
  weights: ScoreWeights
  onChange: (weights: ScoreWeights) => void
  hasResume?: boolean
  mode?: 'jobs' | 'employers'
  /** Without Reset (a search bar bubble's settings, ModifierPopover.tsx). */
  inBubble?: boolean
}


// 2026-12-10 (the owner): "The weights area should be swapped out with 'prioritize'": the bubbles (PriorityBubbles.tsx), which
// set these weights.
const EMPLOYER_KEYS: Array<keyof ScoreWeights> = ['impact', 'audit', 'qualityOfLife']

export default function ScoreWeightSliders({ weights, onChange, hasResume = true, mode = 'jobs', inBubble = false }: ScoreWeightSlidersProps) {
  const keys = mode === 'employers' ? EMPLOYER_KEYS : (Object.keys(DEFAULT_SCORE_WEIGHTS) as Array<keyof ScoreWeights>)
  const isDefaultWeights = keys.every((key) => weights[key] === DEFAULT_SCORE_WEIGHTS[key])

  return (
    <div className="score-weight-sliders">
      <PriorityBubbles weights={weights} onChange={onChange} keys={keys} hasResume={hasResume} />
      {!inBubble && <div className="score-weight-sliders__actions">
        <button
          type="button"
          className="score-weight-sliders__reset-btn"
          onClick={() => onChange({ ...DEFAULT_SCORE_WEIGHTS })}
          disabled={isDefaultWeights}
        >
          Reset all
        </button>
      </div>}
    </div>
  )
}
