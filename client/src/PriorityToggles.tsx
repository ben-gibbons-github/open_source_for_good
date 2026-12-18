// "Prioritize", in the popover under the main search box: the bubbles of PriorityBubbles.tsx (the owner, 2026-12-10, in place of
// the weight sliders of 2026-10-17).
import PriorityBubbles from './PriorityBubbles'
import './PriorityToggles.css'
import type { ScoreWeights } from './ScoreWeightSliders'

interface PriorityTogglesProps {
  weights: ScoreWeights
  onChange: (weights: ScoreWeights) => void
  hasResume?: boolean
  hasLocation?: boolean
  onNeedResume?: () => void
  onNeedLocation?: () => void
}

export default function PriorityToggles(props: PriorityTogglesProps) {
  return (
    <div className="priority-toggles">
      <span className="priority-toggles__title">Prioritize</span>
      <PriorityBubbles {...props} />
    </div>
  )
}
