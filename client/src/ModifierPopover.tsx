// The settings of one search bar bubble (SearchTextEntry.tsx). 2026-10-17 (the owner: "in the search UI, if I click on any
// of the bubbles, it should show UI that allows me to change the settings for that search modifier, or clear it"): a small
// popover under the bubble with the modifier's own controls (App.tsx builds them) and a Clear button. It sits on the page
// (a portal), kept on screen, and closes on a press outside it or its bubble, or on Escape.
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import './ModifierPopover.css'

interface ModifierPopoverProps {
  anchor: HTMLElement
  title: string
  children?: React.ReactNode
  clearLabel: string
  onClear: () => void
  onClose: () => void
  width?: number
}

const MARGIN = 12

export default function ModifierPopover({ anchor, title, children, clearLabel, onClear, onClose, width = 340 }: ModifierPopoverProps) {
  const ref = useRef<HTMLDivElement | null>(null)
  const [style, setStyle] = useState<React.CSSProperties>({ visibility: 'hidden' })

  useLayoutEffect(() => {
    const place = () => {
      const box = anchor.getBoundingClientRect()
      const w = Math.min(width, window.innerWidth - MARGIN * 2)
      const left = Math.max(MARGIN, Math.min(box.left, window.innerWidth - w - MARGIN))
      const top = box.bottom + 6
      const maxHeight = Math.max(160, window.innerHeight - top - MARGIN)
      setStyle({ left, top, width: w, maxHeight })
    }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [anchor, width])

  useEffect(() => {
    const onDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (ref.current?.contains(target) || anchor.contains(target)) return
      // The salary estimates warning is a dialog over the page (GenericPopover): a press in it isn't a press outside.
      if ((target as HTMLElement).closest?.('.generic-popover-overlay')) return
      onClose()
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('pointerdown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown, true)
      document.removeEventListener('keydown', onKey)
    }
  }, [anchor, onClose])

  return createPortal(
    <div ref={ref} className="modifier-popover" role="dialog" aria-label={title} style={style}>
      <div className="modifier-popover__title">{title}</div>
      {children && <div className="modifier-popover__body">{children}</div>}
      <div className="modifier-popover__actions">
        <button type="button" className="modifier-popover__clear" onClick={() => { onClear(); onClose() }}>{clearLabel}</button>
      </div>
    </div>,
    document.body,
  )
}

/** A one-of choice (seniority, agencies, a cause) as a column of radio rows. */
export function ChoiceList<T extends string>({ options, value, onChange, name }: {
  options: Array<{ value: T; label: string }>
  value: T | null
  onChange: (value: T) => void
  name: string
}) {
  return (
    <div className="modifier-choices" role="radiogroup">
      {options.map((option) => (
        <label key={option.value} className={`modifier-choice${option.value === value ? ' modifier-choice--on' : ''}`}>
          <input type="radio" name={name} checked={option.value === value} onChange={() => onChange(option.value)} />
          <span>{option.label}</span>
        </label>
      ))}
    </div>
  )
}
