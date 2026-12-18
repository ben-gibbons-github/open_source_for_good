// One score weight's slider, the same in the search popover (PriorityToggles.tsx), the sidebar's Score weights
// (ScoreWeightSliders.tsx) and its Salary section (SalaryPanel.tsx). 2026-10-17 (the owner: "Change all the slider
// increments to 0.25. Make the weights popover sliders look & work like the sliders in the search popover: the text, the
// increments of 0.25"): one row, label, a thin filled track from off to 4x in quarters, and the level in words with its
// multiple. It moves its own draft while dragged and sends the weight when let go (a search a change). A blocked slider
// (salary before the estimates warning, resume match without a resume) doesn't move: a press calls onBlockedPress.
import React, { useEffect, useState } from 'react'
import './PriorityToggles.css'

export const WEIGHT_MAX = 4
export const WEIGHT_STEP = 0.25

/** The level in words: off, low, normal, high, very high. */
export function levelWord(value: number): string {
  if (value <= 0) return 'Off'
  if (value < 1) return 'Low'
  if (value < 1.5) return 'Normal'
  if (value < 3) return 'High'
  return 'Very high'
}

/** A weight as its multiple, to two decimals at most: "0x", "0.25x", "1.5x". */
export const weightMultiple = (value: number) => `${Number(value.toFixed(2))}x`

interface WeightSliderProps {
  label: string
  hint?: string
  value: number
  onChange: (value: number) => void
  blocked?: boolean
  onBlockedPress?: () => void
  /** A line under the row (a prompt such as "Upload your resume"). */
  note?: React.ReactNode
}

const WeightSlider: React.FC<WeightSliderProps> = ({ label, hint, value, onChange, blocked = false, onBlockedPress, note }) => {
  const [draft, setDraft] = useState(value)
  useEffect(() => { setDraft(value) }, [value])
  const atMost = Math.min(draft, WEIGHT_MAX)
  const words = draft > 0 ? `${levelWord(draft)} ${weightMultiple(draft)}` : 'Off'
  const guard = (event: React.SyntheticEvent) => {
    if (!blocked) return
    event.preventDefault()
    ;(event.target as HTMLElement).blur?.()
    onBlockedPress?.()
  }
  const release = (event: React.SyntheticEvent) => {
    if (blocked) return
    const next = parseFloat((event.target as HTMLInputElement).value)
    if (next !== value) onChange(next)
  }
  return (
    <div className={`priority-slider${draft > 0 ? '' : ' priority-slider--off'}${blocked ? ' priority-slider--blocked' : ''}`} title={hint}>
      <span className="priority-slider__label">{label}</span>
      <input
        type="range"
        className="priority-slider__input"
        min={0}
        max={WEIGHT_MAX}
        step={WEIGHT_STEP}
        value={atMost}
        style={{ '--fill': `${(atMost / WEIGHT_MAX) * 100}%` } as React.CSSProperties}
        aria-label={`${label} weight`}
        aria-valuetext={words}
        onPointerDown={guard}
        onKeyDown={guard}
        onChange={(e) => { if (!blocked) setDraft(parseFloat(e.target.value)) }}
        onPointerUp={release}
        onTouchEnd={release}
        onKeyUp={release}
      />
      <span className="priority-slider__value">{words}</span>
      {note && <span className="priority-slider__note">{note}</span>}
    </div>
  )
}

export default WeightSlider
