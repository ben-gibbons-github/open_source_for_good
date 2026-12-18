import { useRef, type ChangeEvent, type CSSProperties, type RefObject } from 'react'
import { type InsightsPopoverKey } from './usePinnedHoverPopover'
import { type AddedJobDraft, type CompanyTagColor, type UserRatingMode } from './ClientSaveLoad'
import { openReport } from './ReportDialog'
import { setTheme, useTheme, type ThemeChoice } from './theme'

/** Light or dark (a visitor's ask, 2026-10-08); the choice stays in this browser (theme.ts). */
function ThemeSetting() {
  const theme = useTheme()
  return (
    <label className="insights-actions-menu__select-row">
      <span className="insights-actions-menu__select-label">Theme</span>
      <select
        className="insights-actions-menu__select"
        value={theme}
        onChange={(event) => setTheme(event.target.value as ThemeChoice)}
      >
        <option value="light">Light</option>
        <option value="dark">Dark</option>
        <option value="system">Match this device</option>
      </select>
    </label>
  )
}

interface ActionsMenuProps {
  visiblePopover: InsightsPopoverKey | null
  setHoverPopover: (popover: InsightsPopoverKey) => void
  panelRef: RefObject<HTMLDivElement | null>
  panelStyle: CSSProperties
  onExportAllData: () => void
  onExportPageAsCsv: () => void
  onImportAllData: (xmlText: string) => void | Promise<void>
  hiddenCount?: number
  showHiddenJobs?: boolean
  onShowHiddenJobsChange?: (value: boolean) => void
  /** Jobs whose posting has closed (their page is gone): hidden from searches unless this is on. */
  showClosedJobs?: boolean
  onShowClosedJobsChange?: (value: boolean) => void
  /** The Score Tracker (moved here from the sidebar's foot, 2026-10-08): open or closed, and its switch. */
  isTrackerOpen?: boolean
  onToggleTracker?: () => void
  isEnabled: boolean
  onOpenAiCorpus?: () => void
  onRunAuditAllInSearch?: () => void
  onAddJob?: (draft: AddedJobDraft) => void
  onExportPageAsPythonTestJobs?: () => void
  userRatingMode?: UserRatingMode
  onUserRatingModeChange?: (value: UserRatingMode) => void
  hideApplied?: boolean
  onHideAppliedChange?: (value: boolean) => void
  hideTagColors?: CompanyTagColor[]
  onHideTagColorsChange?: (colors: CompanyTagColor[]) => void
  showBatchDebugActions?: boolean
}

export default function ActionsMenu({
  visiblePopover,
  setHoverPopover,
  panelRef,
  panelStyle,
  onExportAllData,
  onExportPageAsCsv,
  onImportAllData,
  hiddenCount = 0,
  showHiddenJobs = false,
  onShowHiddenJobsChange,
  showClosedJobs = false,
  onShowClosedJobsChange,
  isTrackerOpen = false,
  onToggleTracker,
  isEnabled,
}: ActionsMenuProps) {
  const importInputRef = useRef<HTMLInputElement | null>(null)

  const handleImportFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    if (!file) return

    try {
      const xmlText = await file.text()
      await onImportAllData(xmlText)
    } finally {
      event.currentTarget.value = ''
    }
  }

  return (
    <div
      className="app-insights-actions__item"
      onMouseEnter={() => {
        if (isEnabled) setHoverPopover('actions')
      }}
    >
      <button
        type="button"
        className={`app-insights-actions__button ${visiblePopover === 'actions' ? 'app-insights-actions__button--active' : ''}`}
      >
        Actions
      </button>
      <div
        className={`app-insights-hover-panel app-insights-hover-panel--menu ${visiblePopover === 'actions' ? 'app-insights-hover-panel--open' : ''}`}
        ref={panelRef}
        style={panelStyle}
        onMouseEnter={() => {
          if (isEnabled) setHoverPopover('actions')
        }}
      >
        <div className="insights-actions-menu">
          <ThemeSetting />
          {hiddenCount > 0 && (
            <label className="insights-actions-menu__checkbox-row">
              <input
                type="checkbox"
                className="insights-actions-menu__checkbox"
                checked={showHiddenJobs}
                onChange={(event) => onShowHiddenJobsChange?.(event.target.checked)}
              />
              <span>Show hidden jobs ({hiddenCount})</span>
            </label>
          )}
          {onShowClosedJobsChange && (
            <label className="insights-actions-menu__checkbox-row" title="Jobs whose posting page has gone (closed) are hidden unless this is on.">
              <input
                type="checkbox"
                className="insights-actions-menu__checkbox"
                checked={showClosedJobs}
                onChange={(event) => onShowClosedJobsChange(event.target.checked)}
              />
              <span>Show closed opportunities</span>
            </label>
          )}
          {onToggleTracker && (
            <button type="button" className="insights-actions-menu__item" onClick={onToggleTracker} aria-pressed={isTrackerOpen}>
              {isTrackerOpen ? 'Hide score tracker' : 'Score tracker'}
            </button>
          )}
          <button type="button" className="insights-actions-menu__item" onClick={() => openReport({ kind: 'site' })}>
            Give feedback
          </button>
          <button type="button" className="insights-actions-menu__item" onClick={onExportPageAsCsv}>
            Export page to CSV
          </button>
          <button type="button" className="insights-actions-menu__item" onClick={onExportAllData}>
            Export user data as XML
          </button>
          <button type="button" className="insights-actions-menu__item" onClick={() => importInputRef.current?.click()}>
            Import user data XML
          </button>
          <input
            ref={importInputRef}
            type="file"
            accept=".xml,text/xml,application/xml"
            style={{ display: 'none' }}
            onChange={handleImportFileChange}
          />
        </div>
      </div>
    </div>
  )
}
