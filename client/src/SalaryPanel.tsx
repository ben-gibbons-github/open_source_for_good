// The sidebar's Salary section (the owner, 2026-10-15): how much pay counts in the ranking (default 1x since 2026-12-12; the built-in 0.5x base stacks on top, so a default visitor gets 0.5 x 1), and a minimum and maximum
// salary band. Every control waits for the estimates warning (salaryAgreement.tsx). Pay is compared in US dollars a year,
// as the server reads it (server/src/salary/SalaryScore.ts).
import React, { useState } from 'react'
import { requestSalaryAgreement, useSalaryAgreed } from './salaryAgreementStore'
import { cleanSalaryBand, type SalaryBand, type SalaryModel } from './salaryBand'
import { PRIORITY_OPTIONS } from './priorityLevels'
import { DEFAULT_SCORE_WEIGHTS } from './scoreWeightDefaults'
import './SalaryPanel.css'

interface SalaryPanelProps {
  weight: number
  onWeightChange: (weight: number) => void
  band: SalaryBand | null
  onBandChange: (band: SalaryBand | null) => void
  /** The salary scoring model; both omitted hides the control. */
  model?: SalaryModel
  onModelChange?: (model: SalaryModel) => void
  /** No Reset button (a search bar bubble's settings have their own Clear). */
  hideReset?: boolean
}

const thousands = (usd: number | undefined) => (usd ? String(Math.round(usd / 1000)) : '')
const QUICK_MINIMUMS = [40, 60, 80, 100, 150]
const money = (usd: number) => `$${Math.round(usd / 1000)}k`
/** A band in words: "at least $60k", "at most $90k", "$60k to $90k". */
const rangeWords = (band: SalaryBand) => band.minUsd && band.maxUsd ? `${money(band.minUsd)} to ${money(band.maxUsd)}`
  : band.minUsd ? `at least ${money(band.minUsd)}` : `at most ${money(band.maxUsd ?? 0)}`

const SALARY_MODELS: Array<{ value: SalaryModel; label: string; hint: string }> = [
  { value: 'curved', label: 'Curved', hint: 'Pay counts in a straight line up to 80 points at $100k, then eases off toward 100, so very high pay adds less and less.' },
  { value: 'flat', label: 'Flat', hint: 'Every extra $1k of pay is worth 2 more points, with no ceiling: the score can go above 100%, so higher pay keeps pulling ahead.' },
]

const SalaryPanel: React.FC<SalaryPanelProps> = ({ weight, onWeightChange, band, onBandChange, model, onModelChange, hideReset = false }) => {
  const agreed = useSalaryAgreed()
  const [min, setMin] = useState(thousands(band?.minUsd))
  const [max, setMax] = useState(thousands(band?.maxUsd))
  // The parent remounts this panel (its key) when the weight or band changes elsewhere.

  const guard = (event: React.SyntheticEvent) => {
    if (agreed) return
    event.preventDefault()
    ;(event.target as HTMLElement).blur?.()
    requestSalaryAgreement(() => {})
  }
  const applyBand = (nextMin: string, nextMax: string) => {
    // Thousands, but a full figure (1,000 or more, "60000") is taken as dollars.
    const toUsd = (value: string) => (Number(value) > 0 ? (Number(value) >= 1000 ? Number(value) : Number(value) * 1000) : undefined)
    let minUsd = toUsd(nextMin)
    let maxUsd = toUsd(nextMax)
    // Ends typed the wrong way round are swapped.
    if (minUsd && maxUsd && minUsd > maxUsd) [minUsd, maxUsd] = [maxUsd, minUsd]
    setMin(thousands(minUsd)); setMax(thousands(maxUsd))
    onBandChange(cleanSalaryBand({ minUsd, maxUsd }))
  }

  return (
    <div className="salary-panel">
      {/* Round 13 (2026-12-11, the owner): no button that opens a popover, just the dropdown and its name. Changing it waits for the estimates warning like every salary control. */}
      <label className="salary-panel__weight">
        <span>Salary weight</span>
        <select
          value={weight}
          aria-label="Salary weight"
          onChange={(event) => {
            const next = Number(event.target.value)
            if (agreed) onWeightChange(next)
            else requestSalaryAgreement(() => onWeightChange(next))
          }}
        >
          {(PRIORITY_OPTIONS.includes(weight) ? PRIORITY_OPTIONS : [...PRIORITY_OPTIONS, weight].sort((a, b) => a - b)).map((option) => <option key={option} value={option}>{option}x</option>)}
        </select>
      </label>
      <div className="salary-hint">Scored from posted pay, else an estimate.</div>
      {model && onModelChange && <fieldset className="salary-panel__model">
        {/* 2026-12-15 (the owner): "Salary scoring model", curved (the original) or flat, each with what it means. */}
        <legend className="salary-panel__band-title">Salary scoring model</legend>
        {SALARY_MODELS.map((option) => (
          <label key={option.value} className={`salary-panel__model-option${model === option.value ? ' salary-panel__model-option--on' : ''}`}>
            <input
              type="radio" name="salary-model" value={option.value} checked={model === option.value}
              onChange={() => { if (agreed) onModelChange(option.value); else requestSalaryAgreement(() => onModelChange(option.value)) }}
            />
            <span className="salary-panel__model-text">
              <span className="salary-panel__model-name">{option.label}</span>
              <span className="salary-hint">{option.hint}</span>
            </span>
          </label>
        ))}
      </fieldset>}
      {agreed && <div className="salary-panel__band">
        {/* 2026-10-17 (the owner: "The min / max salary UI isn't very clear"): "Pay range", yearly in US dollars, two
            fields with $ and k around the number (60 is $60,000; a full figure such as 60000 is read as dollars), quick
            "at least" picks, and the range in words. */}
        <div className="salary-panel__band-head">
          <span className="salary-panel__band-title">Pay range</span>
          <span className="salary-panel__band-unit">Yearly, US dollars</span>
        </div>
        <div className="salary-panel__band-row">
          <label className="salary-panel__field">
            <span className="salary-panel__field-label">At least</span>
            <span className="salary-panel__money">
              <span aria-hidden="true">$</span>
              <input
                type="number" inputMode="numeric" min={0} step={5} placeholder="any" value={min}
                aria-label="Lowest yearly pay, thousands of US dollars"
                onPointerDown={guard} onFocus={guard} onKeyDown={guard}
                onChange={(e) => { if (agreed) setMin(e.target.value) }}
                onBlur={() => { if (agreed) applyBand(min, max) }}
                onKeyUp={(e) => { if (agreed && e.key === 'Enter') applyBand(min, max) }}
              />
              <span aria-hidden="true">k</span>
            </span>
          </label>
          <span className="salary-panel__to" aria-hidden="true">to</span>
          <label className="salary-panel__field">
            <span className="salary-panel__field-label">At most</span>
            <span className="salary-panel__money">
              <span aria-hidden="true">$</span>
              <input
                type="number" inputMode="numeric" min={0} step={5} placeholder="any" value={max}
                aria-label="Highest yearly pay, thousands of US dollars"
                onPointerDown={guard} onFocus={guard} onKeyDown={guard}
                onChange={(e) => { if (agreed) setMax(e.target.value) }}
                onBlur={() => { if (agreed) applyBand(min, max) }}
                onKeyUp={(e) => { if (agreed && e.key === 'Enter') applyBand(min, max) }}
              />
              <span aria-hidden="true">k</span>
            </span>
          </label>
        </div>
        <div className="salary-panel__picks" role="group" aria-label="Quick picks">
          {QUICK_MINIMUMS.map((thousand) => {
            const on = band?.minUsd === thousand * 1000 && !band?.maxUsd
            return (
              <button
                key={thousand}
                type="button"
                className={`salary-panel__pick${on ? ' salary-panel__pick--on' : ''}`}
                aria-pressed={on}
                onClick={() => { setMin(String(thousand)); setMax(''); applyBand(String(thousand), '') }}
              >${thousand}k+</button>
            )
          })}
        </div>
        <div className="salary-hint">
          {band ? <>Only jobs paying {rangeWords(band)} a year, by posted pay, else our estimate. </> : 'Any pay: no jobs are left out. '}
          {band && <button type="button" className="salary-panel__clear-link" onClick={() => { setMin(''); setMax(''); onBandChange(null) }}>Clear range</button>}
        </div>
      </div>}
      {/* 2026-10-17 (the owner: "add reset button to salary popover"): back to the defaults, 1x (0.5 x 1 counted) and no range. */}
      {!hideReset && <div className="score-weight-sliders__actions">
        <button
          type="button"
          className="score-weight-sliders__reset-btn"
          disabled={weight === DEFAULT_SCORE_WEIGHTS.salary && !band}
          onClick={() => {
            setMin(''); setMax('')
            if (band) onBandChange(null)
            if (weight !== DEFAULT_SCORE_WEIGHTS.salary) onWeightChange(DEFAULT_SCORE_WEIGHTS.salary)
          }}
        >
          Reset
        </button>
      </div>}
    </div>
  )
}

export default SalaryPanel
