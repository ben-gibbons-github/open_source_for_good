// An employer tile's options menu (the owner, 2026-10-15: employer tiles "should have a dots dropdown menu instead with a
// flag option in the dropdown menu"), in the job tiles' dropdown style (JobTileDropdown.tsx).
import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'
import { openReport } from './ReportDialog'

export default function EmployerTileMenu({ employerName }: { employerName: string }) {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDocumentMouseDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) setOpen(false)
    }
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDocumentMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocumentMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  return (
    <div
      className={`job-tile-dropdown${open ? ' job-tile-dropdown--open' : ''}`}
      ref={containerRef}
      onClick={(event) => event.stopPropagation()}
    >
      <button
        type="button"
        className="job-tile-dropdown-trigger"
        onClick={() => setOpen((value) => !value)}
        aria-label="Employer options"
        aria-expanded={open}
        aria-haspopup="true"
        title="Employer options"
      >
        <Icon name="more_vert" />
      </button>
      {open && (
        <div className="job-tile-dropdown-menu" role="menu">
          <button
            type="button"
            className="job-tile-dropdown-item"
            role="menuitem"
            onClick={() => {
              openReport({ kind: 'employer', targetKey: employerName, targetLabel: employerName })
              setOpen(false)
            }}
          >
            <span className="dropdown-item-icon dropdown-item-icon--plain"><Icon name="flag" /></span>
            <span className="dropdown-item-label">Report wrong information about this employer</span>
          </button>
        </div>
      )}
    </div>
  )
}
