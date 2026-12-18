// "Prioritize" (the owner, 2026-12-10): a bubble for each thing a search can favour. Off is the score's normal weight; ticking it
// makes it 2x, and its dropdown picks 0.5x, 1x, 2x, 3x, 4x or 6x (picking the normal weight unticks it). The score weights stay
// underneath: a bubble only sets one. Salary waits for the estimates warning (salaryAgreement.tsx); resume match needs a resume and nearby a location.
import { startTransition, useState } from 'react'
import './PriorityBubbles.css'
import type { ScoreWeights } from './ScoreWeightSliders'
import { isPrioritized, toggledWeight, PRIORITY_OPTIONS } from './priorityLevels'
import { DEFAULT_SCORE_WEIGHTS } from './scoreWeightDefaults'
import { ORG_HEALTH } from './scoreNames'
import { requestSalaryAgreement, useSalaryAgreed } from './salaryAgreementStore'

type Key = keyof ScoreWeights

const BUBBLES: Array<{ key: Key; label: string; hint: string }> = [
  { key: 'impact', label: 'Impact', hint: 'Roles at employers doing more good' },
  { key: 'resume', label: 'Resume match', hint: 'Jobs that fit your resume' },
  { key: 'location', label: 'Nearby', hint: 'Jobs near your location' },
  { key: 'fresh', label: 'Freshness', hint: 'Recently posted jobs' },
  { key: 'salary', label: 'Salary', hint: 'Higher pay, posted or estimated' },
  { key: 'audit', label: ORG_HEALTH, hint: 'Stable, well-run employers' },
  { key: 'qualityOfLife', label: 'Quality of life', hint: 'Pay, benefits and work-life balance at the employer' },
]

interface PriorityBubblesProps {
  weights: ScoreWeights
  onChange: (weights: ScoreWeights) => void
  /** Which bubbles to show (all of them when left out). */
  keys?: Key[]
  hasResume?: boolean
  hasLocation?: boolean
  onNeedResume?: () => void
  onNeedLocation?: () => void
}

export default function PriorityBubbles({ weights, onChange, keys, hasResume = true, hasLocation = true, onNeedResume, onNeedLocation }: PriorityBubblesProps) {
  const salaryAgreed = useSalaryAgreed()
  // A tick shows at once: the bubbles keep their own copy, and the rest of the page follows when it can.
  const [draft, setDraft] = useState(weights)
  const [synced, setSynced] = useState(weights)
  if (synced !== weights) {
    setSynced(weights)
    setDraft(weights)
  }
  const set = (key: Key, value: number) => {
    const next = { ...draft, [key]: value }
    setDraft(next)
    startTransition(() => onChange(next))
  }

  return (
    <div className="priority-bubbles" role="group" aria-label="Prioritize">
      {BUBBLES.filter((bubble) => !keys || keys.includes(bubble.key)).map(({ key, label, hint }) => {
        const missing = (key === 'resume' && !hasResume) || (key === 'location' && !hasLocation)
        const on = !missing && isPrioritized(key, draft[key])
        const need = key === 'resume' ? onNeedResume : key === 'location' ? onNeedLocation : undefined
        const toggle = () => {
          if (missing) { need?.(); return }
          if (key === 'salary' && !salaryAgreed) { requestSalaryAgreement(() => set('salary', 2)); return }
          set(key, toggledWeight(key, draft[key]))
        }
        const title = missing ? (key === 'resume' ? 'Upload your resume to use this' : 'Choose your location to use this') : hint
        return (
          <span key={key} className={`priority-bubble${on ? ' priority-bubble--on' : ''}${missing ? ' priority-bubble--missing' : ''}`}>
            <button type="button" className="priority-bubble__toggle" aria-pressed={on} onClick={toggle} disabled={missing && !need} title={title}>
              <span>{label}</span>
            </button>
            {on && (
              <select
                className="priority-bubble__level"
                aria-label={`${label} priority`}
                value={draft[key]}
                onChange={(event) => {
                  const value = Number(event.target.value)
                  // Picking the normal weight removes the dropdown: keep focus on the bubble so the search popover stays open.
                  if (value === DEFAULT_SCORE_WEIGHTS[key]) event.target.parentElement?.querySelector('button')?.focus()
                  set(key, value)
                }}
              >
                {PRIORITY_OPTIONS.map((option) => <option key={option} value={option}>{option}x</option>)}
              </select>
            )}
          </span>
        )
      })}
    </div>
  )
}
