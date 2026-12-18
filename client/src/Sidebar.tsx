import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import Icon from './Icon'
import BrandLeaf from './BrandLeaf'
import { LocationChooser } from './LocationPopover'
import { ResumeChooser } from './ResumePopover'
import ScoreWeightSliders, { type ScoreWeights } from './ScoreWeightSliders'
import TagCloudPanel, { type TagCloudEntry } from './TagCloudPanel'
import type { SitePage } from './sitePageRoute'
import SalaryPanel from './SalaryPanel'
import { salaryBandLabel, type SalaryBand, type SalaryModel } from './salaryBand'
import { DEFAULT_SCORE_WEIGHTS } from './scoreWeightDefaults'
import { type CompanyTagColor, type MiddlemanFilter } from './ClientSaveLoad'
import { MIDDLEMAN_OPTIONS, TAG_COLOR_LABELS, workArrangementLabel } from './filterLabels'
import {
  EMPLOYER_IMPACT_CATEGORIES,
  EMPLOYER_IMPACT_CATEGORY_LABELS,
  EMPLOYER_IMPACT_CATEGORY_SYMBOLS,
  type EmployerImpactCategory,
} from './EmployerImpactCategory'

type AccordionKey = 'location' | 'resume' | 'work' | 'seniority' | 'middlemen' | 'cause' | 'weights' | 'salary' | 'tags'
type SidebarRoute = 'jobs' | 'saved' | 'scored' | 'hidden' | 'companies' | 'saved-employers'

interface SidebarProps {
  savedCount: number
  savedEmployerCount: number
  userScoredCount: number
  hiddenCount: number
  activeRoute: SidebarRoute
  isEmployerDetail: boolean
  locationText: string
  /** Where to search: the Location section, a copy of the top bar's location chooser beside the other filters (a visitor's ask, 2026-10-08). */
  onSelectLocation: (locationText: string) => void
  /** The Resume section: a copy of the top bar's "AI Match Resume" dropdown (a visitor's ask, 2026-10-08). */
  uploadedResumeName: string
  resumeText: string
  isResumeLoading: boolean
  /** The search text: résumé terms in it are highlighted. */
  query: string
  onResumeUpload: (file: File) => void | string | Promise<void | string>
  onRecalculate: () => void
  /** Removes the résumé from the search and from this browser. */
  onResumeClear: () => void
  /** The résumé matching on/off switch (ResumeChooser). */
  resumeMatchingEnabled?: boolean
  onResumeMatchingChange?: (enabled: boolean) => void
  includeRemoteJobs: boolean
  includeInPersonJobs: boolean
  includeHybridJobs: boolean
  onIncludeRemoteJobsChange: (value: boolean) => void
  onIncludeInPersonJobsChange: (value: boolean) => void
  onIncludeHybridJobsChange: (value: boolean) => void
  hasResume: boolean
  hasLocation: boolean
  /** The seniority filter: one level, or null for any (jobs searches only). */
  seniority: string | null
  onSeniorityChange: (level: string | null) => void
  /** Jobs shown under a staffing agency or a job board (the job tile's badge): shown, hidden, or the only ones (jobs searches only). */
  middlemen: MiddlemanFilter
  onMiddlemenChange: (filter: MiddlemanFilter) => void
  selectedCategory: EmployerImpactCategory | null
  onCategoryChange: (category: EmployerImpactCategory | null) => void
  scoreWeights: ScoreWeights
  onScoreWeightsChange: (weights: ScoreWeights) => void
  /** 2026-10-15: the salary band (salaryBand.ts); the Salary section sets it and salary's weight. */
  salaryBand: SalaryBand | null
  onSalaryBandChange: (band: SalaryBand | null) => void
  /** 2026-12-15: the salary scoring model ('curved' or 'flat'). */
  salaryModel: SalaryModel
  onSalaryModelChange: (model: SalaryModel) => void
  availableTagColors: CompanyTagColor[]
  hideTagColors: CompanyTagColor[]
  onHideTagColorsChange: (colors: CompanyTagColor[]) => void
  searchDebugEnabled: boolean
  promptVersions: string[]
  selectedPromptVersion: string
  onPromptVersionChange: (version: string) => void
  /** The index's job count: its tag cloud shows once there are jobs (the totals line is at the page's bottom right, App.tsx). */
  totalJobs: number
  tagCloud: TagCloudEntry[]
  onTagCloudOpen: () => void
  onTagCloudWordClick: (word: string) => void
  /** Opens the Sources or Contact page (links beside Tag cloud). */
  onOpenSitePage?: (page: SitePage) => void
  /** Phones: the sidebar is a drawer from the left, opened from the mobile bar's Filters button. */
  isMobileOpen?: boolean
  onMobileClose?: () => void
}

interface AccordionProps {
  icon: string
  title: string
  badge?: string
  /** The badge's whole text when it shows a short form (the place's full name). */
  badgeTitle?: string
  /** 'mint' highlights an active selection; 'neutral' is a plain count. */
  badgeTone?: 'mint' | 'neutral'
  isOpen: boolean
  onToggle: () => void
  panelClassName?: string
  panelWidth?: number
  disabled?: boolean
  /** A small tile in the sidebar's 2-wide grid (when the sidebar is short of room): its short title, a dot for its badge. */
  tile?: boolean
  shortTitle?: string
  children: ReactNode
}

function Accordion({ icon, title, badge, badgeTitle, badgeTone = 'neutral', isOpen, onToggle, panelClassName, panelWidth = 560, disabled = false, tile = false, shortTitle, children }: AccordionProps) {
  const accordionRef = useRef<HTMLDivElement | null>(null)
  const panelRef = useRef<HTMLDivElement | null>(null)
  const [panelStyle, setPanelStyle] = useState<CSSProperties>({})

  useLayoutEffect(() => {
    if (!isOpen) {
      setPanelStyle((current) => Object.keys(current).length > 0 ? {} : current)
      return
    }

    const updatePlacement = () => {
      if (!accordionRef.current || !panelRef.current) return

      const margin = 12
      const gap = 8
      const viewportWidth = window.innerWidth
      const viewportHeight = window.innerHeight
      const resolvedPanelWidth = Math.min(panelWidth, viewportWidth - margin * 2)
      const triggerRect = accordionRef.current.getBoundingClientRect()

      panelRef.current.style.width = `${resolvedPanelWidth}px`
      // Its natural height: a cap from the last placement would make it look as if it fits.
      panelRef.current.style.maxHeight = ''
      const panelHeight = panelRef.current.offsetHeight

      let left = Math.max(margin, Math.min(triggerRect.left, viewportWidth - resolvedPanelWidth - margin))
      let top = triggerRect.bottom + gap
      let maxHeight: number | undefined

      // Below its button when it fits; otherwise out to the right of it (the owner's ask, 2026-10-10: "pop out to the right.
      // The button should never be covered by its own popover"), level with the button and kept on screen.
      if (top + panelHeight > viewportHeight - margin) {
        const besideLeft = triggerRect.right + gap
        if (besideLeft + resolvedPanelWidth <= viewportWidth - margin) {
          left = besideLeft
          top = Math.max(margin, Math.min(triggerRect.top, viewportHeight - margin - panelHeight))
          if (panelHeight > viewportHeight - margin * 2) maxHeight = viewportHeight - margin * 2
        } else {
          // No room to the right (a narrow window): below or above the button, whichever has more room, scrolling inside.
          const below = viewportHeight - margin - (triggerRect.bottom + gap)
          const above = triggerRect.top - gap - margin
          if (above > below && panelHeight > below) {
            maxHeight = Math.min(panelHeight, above)
            top = triggerRect.top - gap - maxHeight
          } else {
            maxHeight = Math.max(120, below)
          }
        }
      }

      setPanelStyle({
        left: `${left}px`,
        top: `${top}px`,
        width: `${resolvedPanelWidth}px`,
        ...(maxHeight !== undefined ? { maxHeight: `${maxHeight}px`, overflowY: 'auto' as const } : {}),
      })
    }

    updatePlacement()
    window.addEventListener('resize', updatePlacement)
    window.addEventListener('scroll', updatePlacement, true)
    // A panel that grows or shrinks from inside (Score weights' More, 2026-10-17: it ran off the bottom of the screen until
    // the page scrolled) is placed again.
    const content = panelRef.current?.firstElementChild as HTMLElement | null | undefined
    let lastHeight = content?.offsetHeight ?? 0
    const observer = !content || typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
      if (content.offsetHeight === lastHeight) return
      lastHeight = content.offsetHeight
      updatePlacement()
    })
    if (observer && content) observer.observe(content)

    return () => {
      window.removeEventListener('resize', updatePlacement)
      window.removeEventListener('scroll', updatePlacement, true)
      observer?.disconnect()
    }
  }, [isOpen, children, panelWidth])

  return (
    <div className={`sf-accordion${isOpen ? ' sf-accordion--open' : ''}${tile ? ' sf-accordion--tile' : ''}`} ref={accordionRef}>
      <button
        type="button"
        className="sf-accordion__trigger"
        onClick={onToggle}
        disabled={disabled}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        title={tile ? [title, badgeTitle ?? badge].filter(Boolean).join(': ') : undefined}
      >
        <Icon name={icon} className="sf-accordion__icon" />
        <span className="sf-accordion__title">{tile ? shortTitle ?? title : title}</span>
        {badge && (tile
          ? <span className={`sf-badge-dot sf-badge-dot--${badgeTone}`} aria-label={badge} />
          : <span className={`sf-badge sf-badge--${badgeTone}`} title={badgeTitle}>{badge}</span>)}
        {!tile && <Icon name="expand_more" className="sf-accordion__chevron" />}
      </button>
      {isOpen && <div className={`sf-accordion__panel${panelClassName ? ` ${panelClassName}` : ''}`} ref={panelRef} style={panelStyle}>{children}</div>}
    </div>
  )
}

const SHOW_SCORED_NAV_ITEM = false
const SHOW_COMPANIES_NAV_ITEM = true
const SHOW_HIDDEN_NAV_ITEM = false

const NAV_ITEMS: Array<{ key: SidebarRoute; icon: string; label: string; countTone: 'mint' | 'neutral' }> = [
  { key: 'saved', icon: 'bookmark_border', label: 'Saved Jobs', countTone: 'mint' },
  { key: 'scored', icon: 'star_rate', label: 'User Scored Jobs', countTone: 'mint' },
  { key: 'hidden', icon: 'visibility_off', label: 'Hidden Jobs', countTone: 'neutral' },
  { key: 'companies', icon: 'domain', label: 'Employers', countTone: 'neutral' },
  { key: 'saved-employers', icon: 'bookmark_border', label: 'Saved Employers', countTone: 'mint' },
]

const CLOSED_SECTIONS: Record<AccordionKey, boolean> = { location: false, resume: false, work: false, seniority: false, middlemen: false, cause: false, weights: false, salary: false, tags: false }

/** The Location section's badge: a place's first part ("San Mateo" for "San Mateo, California, United States"). */
function shortPlace(locationText: string): string {
  return locationText.split(',')[0].trim() || 'Global Remote'
}

/**
 * The sidebar's layouts by the room it has (a visitor's ask, 2026-10-08: "Location, resume, and work arrangement are the
 * most important items and should always stay large if possible"): 0 every section full size; 1 the other sections as a
 * 2-wide grid of small tiles; 2 Work Arrangement folded into a section too.
 */
type SidebarLayout = 0 | 1 | 2
// A grid row's height (a tile and the gap below it), for a grid not yet measured.
const TILE_ROW = 44

/** The seniority filter's levels, as the server names them (server searchIndex/seniority.ts), lowest first. */
export const SENIORITY_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'intern', label: 'Internship' },
  { value: 'entry', label: 'Entry level' },
  { value: 'mid', label: 'Mid level' },
  { value: 'senior', label: 'Senior' },
  { value: 'lead', label: 'Lead' },
  { value: 'manager', label: 'Manager' },
  { value: 'director', label: 'Director' },
  { value: 'executive', label: 'Executive' },
]



export default function Sidebar({
  savedCount,
  savedEmployerCount,
  userScoredCount,
  hiddenCount,
  activeRoute,
  isEmployerDetail,
  locationText,
  onSelectLocation,
  uploadedResumeName,
  resumeText,
  isResumeLoading,
  query,
  onResumeUpload,
  onRecalculate,
  onResumeClear,
  resumeMatchingEnabled,
  onResumeMatchingChange,
  includeRemoteJobs,
  includeInPersonJobs,
  includeHybridJobs,
  onIncludeRemoteJobsChange,
  onIncludeInPersonJobsChange,
  onIncludeHybridJobsChange,
  hasResume,
  hasLocation,
  seniority,
  onSeniorityChange,
  middlemen,
  onMiddlemenChange,
  selectedCategory,
  onCategoryChange,
  scoreWeights,
  onScoreWeightsChange,
  salaryBand,
  onSalaryBandChange,
  salaryModel,
  onSalaryModelChange,
  availableTagColors,
  hideTagColors,
  onHideTagColorsChange,
  searchDebugEnabled,
  promptVersions,
  selectedPromptVersion,
  onPromptVersionChange,
  totalJobs,
  tagCloud,
  onTagCloudOpen,
  onTagCloudWordClick,
  onOpenSitePage,
  isMobileOpen = false,
  onMobileClose,
}: SidebarProps) {
  const [openSections, setOpenSections] = useState<Record<AccordionKey, boolean>>({ ...CLOSED_SECTIONS })
  const [isTagCloudOpen, setIsTagCloudOpen] = useState(false)
  const [layout, setLayout] = useState<SidebarLayout>(0)
  const isGrid = layout >= 1
  const isWorkCompact = layout === 2
  const filtersRef = useRef<HTMLElement | null>(null)
  const sidebarScrollRef = useRef<HTMLDivElement | null>(null)
  const sidebarContentRef = useRef<HTMLDivElement | null>(null)
  const expandedWorkRef = useRef<HTMLElement | null>(null)
  const compactWorkRef = useRef<HTMLDivElement | null>(null)
  const secondaryRef = useRef<HTMLDivElement | null>(null)
  // Each form's height as last measured (the form not shown can't be measured): Work Arrangement open and folded, the other
  // sections as a list and as a grid.
  const heightsRef = useRef({ workOpen: 0, workFolded: 0, list: 0, grid: 0 })
  const toggle = (key: AccordionKey) => {
    setOpenSections((prev) => (prev[key] ? { ...CLOSED_SECTIONS } : { ...CLOSED_SECTIONS, [key]: true }))
  }
  const closeAll = () => setOpenSections({ ...CLOSED_SECTIONS })
  const isSearchEnabled = activeRoute === 'jobs' || activeRoute === 'companies'
  useEffect(() => {
    if (!isSearchEnabled) {
      setOpenSections({ ...CLOSED_SECTIONS })
    }
  }, [isSearchEnabled])

  useLayoutEffect(() => {
    const outerHeight = (element: HTMLElement | null) => {
      if (!element) return 0
      const height = element.getBoundingClientRect().height
      if (height === 0) return 0
      const style = window.getComputedStyle(element)
      return height + parseFloat(style.marginTop) + parseFloat(style.marginBottom)
    }

    const updateLayout = () => {
      const scroll = sidebarScrollRef.current
      const content = sidebarContentRef.current
      const sidebar = scroll?.closest('.sf-sidebar')
      if (!scroll || !content || !sidebar) return
      // On phones the sidebar is a drawer that scrolls, and a section opens in place: every section stays full size.
      if (window.matchMedia('(max-width: 760px)').matches) {
        setLayout(0)
        return
      }
      const heights = heightsRef.current
      const shownGrid = sidebar.classList.contains('sf-sidebar--grid')
      const shownFolded = sidebar.classList.contains('sf-sidebar--compact-work')
      const work = shownFolded ? outerHeight(compactWorkRef.current) : outerHeight(expandedWorkRef.current)
      const secondary = outerHeight(secondaryRef.current)
      if (work > 0) heights[shownFolded ? 'workFolded' : 'workOpen'] = work
      if (secondary > 0) heights[shownGrid ? 'grid' : 'list'] = secondary
      const tiles = secondaryRef.current?.querySelectorAll(':scope > .sf-accordion').length ?? 0
      const list = heights.list || secondary
      const grid = heights.grid || Math.ceil(tiles / 2) * TILE_ROW
      const workOpen = heights.workOpen || work
      const rest = content.getBoundingClientRect().height - work - secondary
      const scrollStyle = window.getComputedStyle(scroll)
      const available = scroll.clientHeight - parseFloat(scrollStyle.paddingTop) - parseFloat(scrollStyle.paddingBottom) + 1
      setLayout(rest + workOpen + list <= available ? 0 : rest + workOpen + grid <= available ? 1 : 2)
    }

    updateLayout()
    const observer = new ResizeObserver(updateLayout)
    ;[sidebarScrollRef.current, sidebarContentRef.current, filtersRef.current].forEach((element) => {
      if (element) observer.observe(element)
    })
    window.addEventListener('resize', updateLayout)

    return () => {
      observer.disconnect()
      window.removeEventListener('resize', updateLayout)
    }
  }, [])

  const handleRemoteChange = (checked: boolean) => {
    if (!checked && !includeInPersonJobs && !includeHybridJobs) {
      onIncludeInPersonJobsChange(true)
    }
    onIncludeRemoteJobsChange(checked)
  }

  const handleInPersonChange = (checked: boolean) => {
    if (!checked && !includeRemoteJobs && !includeHybridJobs) {
      onIncludeInPersonJobsChange(true)
      return
    }
    onIncludeInPersonJobsChange(checked)
  }

  const handleHybridChange = (checked: boolean) => {
    if (!checked && !includeRemoteJobs && !includeInPersonJobs) {
      onIncludeInPersonJobsChange(true)
      return
    }
    onIncludeHybridJobsChange(checked)
  }

  useEffect(() => {
    if (!Object.values(openSections).some(Boolean)) return

    const handleDocumentMouseDown = (event: MouseEvent) => {
      if (!filtersRef.current) return
      if (!filtersRef.current.contains(event.target as Node)) closeAll()
    }

    const handleDocumentKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeAll()
    }

    document.addEventListener('mousedown', handleDocumentMouseDown)
    document.addEventListener('keydown', handleDocumentKeyDown)

    return () => {
      document.removeEventListener('mousedown', handleDocumentMouseDown)
      document.removeEventListener('keydown', handleDocumentKeyDown)
    }
  }, [openSections])

  useEffect(() => {
    if (!isTagCloudOpen) return

    const handleDocumentMouseDown = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null
      const tagCloudContainer = target?.closest?.('.sf-footer-tag-cloud')
      if (!tagCloudContainer) {
        setIsTagCloudOpen(false)
      }
    }

    document.addEventListener('mousedown', handleDocumentMouseDown)
    return () => document.removeEventListener('mousedown', handleDocumentMouseDown)
  }, [isTagCloudOpen])

  const employerWeightKeys: Array<keyof ScoreWeights> = ['impact', 'location', 'audit', 'qualityOfLife', 'salary']
  const useEmployerWeights = activeRoute === 'companies' && !isEmployerDetail
  const changedWeightCount = (useEmployerWeights ? employerWeightKeys : Object.keys(scoreWeights) as Array<keyof ScoreWeights>)
    .filter((key) => scoreWeights[key] !== DEFAULT_SCORE_WEIGHTS[key]).length
  const salaryBadge = salaryBand
    ? salaryBandLabel(salaryBand)
    : scoreWeights.salary !== DEFAULT_SCORE_WEIGHTS.salary ? `×${Number(scoreWeights.salary.toFixed(2))}` : undefined
  // A badge on Work Arrangement when it isn't every arrangement ("No hybrid", "In person only"), as the other sections have.
  const workBadge = workArrangementLabel(includeRemoteJobs, includeInPersonJobs, includeHybridJobs)
  const navCounts: Record<string, number> = { saved: savedCount, scored: userScoredCount, hidden: hiddenCount, 'saved-employers': savedEmployerCount }
  const visibleNavItems = NAV_ITEMS.filter(({ key }) => {
    if (key === 'saved') return savedCount > 0
    if (key === 'scored') return SHOW_SCORED_NAV_ITEM && userScoredCount > 0
    if (key === 'hidden') return SHOW_HIDDEN_NAV_ITEM && hiddenCount > 0
    if (key === 'companies') return SHOW_COMPANIES_NAV_ITEM
    if (key === 'saved-employers') return savedEmployerCount > 0
    return true
  })
  const hasTotals = totalJobs > 0
  useEffect(() => {
    if (!isMobileOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onMobileClose?.()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [isMobileOpen, onMobileClose])

  const getRouteHref = (route: SidebarRoute): string => {
    const params = new URLSearchParams()
    if (locationText.trim()) {
      params.set('loc', locationText.trim())
    }
    const search = params.toString()
    return `#/${route}${search ? `?${search}` : ''}`
  }

  return (
    <>
    {isMobileOpen && <div className="sf-backdrop" onClick={onMobileClose} aria-hidden="true" />}
    <aside className={`sf-sidebar${isGrid ? ' sf-sidebar--grid' : ''}${isWorkCompact ? ' sf-sidebar--compact-work' : ''}${isMobileOpen ? ' sf-sidebar--mobile-open' : ''}`} aria-label="Sidebar">
      <div className="sf-brand">
        <span className="sf-brand__mark"><BrandLeaf /></span>
        <span className="sf-brand__text">
          <span className="sf-brand__name">Open Source for Good</span>
          {selectedCategory && <span className="sf-brand__category">{EMPLOYER_IMPACT_CATEGORY_LABELS[selectedCategory]}</span>}
        </span>
        <button type="button" className="sf-brand__close" onClick={onMobileClose} aria-label="Close filters and menu">
          <Icon name="close" />
        </button>
      </div>

      <div className="sf-sidebar__scroll" ref={sidebarScrollRef}>
        <div className="sf-sidebar__content" ref={sidebarContentRef}>
        <nav className="sf-nav" aria-label="Primary">
          <a className={`sf-nav__link${activeRoute === 'jobs' ? ' sf-nav__link--active' : ''}`} href={getRouteHref('jobs')} aria-current={activeRoute === 'jobs' ? 'page' : undefined}>
            <Icon name="explore" />
            <span>Issues</span>
          </a>
          {visibleNavItems.map(({ key, icon, label, countTone }) => (
            <a
              key={key}
              className={`sf-nav__link${activeRoute === key ? ' sf-nav__link--active' : ''}`}
              href={getRouteHref(key)}
              aria-current={activeRoute === key ? 'page' : undefined}
            >
              <Icon name={icon} />
              <span>{label}</span>
              {navCounts[key] > 0 && <span className={`sf-nav__count sf-nav__count--${countTone}`}>{navCounts[key]}</span>}
            </a>
          ))}
        </nav>

        <section
          className={`sf-filters${isSearchEnabled ? '' : ' sf-filters--disabled'}`}
          aria-label="Filters and preferences"
          aria-disabled={!isSearchEnabled}
          title={isSearchEnabled ? undefined : 'Filters apply to Discover and Employers searches'}
          ref={filtersRef}
        >
          <div className="sf-filters__heading">
            <span>FILTERS &amp; PREFERENCES</span>
          </div>

          <Accordion
            icon="public"
            title="Location"
            badge={shortPlace(locationText)}
            badgeTitle={locationText.trim() || 'Global Remote'}
            badgeTone={locationText.trim() ? 'mint' : 'neutral'}
            isOpen={openSections.location}
            onToggle={() => toggle('location')}
            panelWidth={300}
            disabled={!isSearchEnabled}
          >
            <LocationChooser
              variant="sidebar"
              locationText={locationText}
              onSelectLocation={onSelectLocation}
              includeRemoteJobs={includeRemoteJobs}
              includeInPersonJobs={includeInPersonJobs}
              onIncludeRemoteJobsChange={handleRemoteChange}
              onIncludeInPersonJobsChange={handleInPersonChange}
              onChosen={closeAll}
            />
          </Accordion>

          <Accordion
            icon="description"
            title="Resume"
            badge={hasResume ? (resumeMatchingEnabled === false ? 'Paused' : 'Active') : undefined}
            badgeTitle={uploadedResumeName ? `${uploadedResumeName}${resumeMatchingEnabled === false ? ' (paused)' : ''}` : undefined}
            badgeTone={resumeMatchingEnabled === false ? 'neutral' : 'mint'}
            isOpen={openSections.resume}
            onToggle={() => toggle('resume')}
            panelWidth={300}
            disabled={!isSearchEnabled}
          >
            <section className="sf-cause sf-resume" aria-label="Resume">
              <ResumeChooser
                variant="sidebar"
                uploadedResumeName={uploadedResumeName}
                resumeText={resumeText}
                isResumeLoading={isResumeLoading}
                query={query}
                onResumeUpload={onResumeUpload}
                onRecalculate={onRecalculate}
                onResumeClear={onResumeClear}
                matchingEnabled={resumeMatchingEnabled}
                onMatchingChange={onResumeMatchingChange}
                onDone={closeAll}
              />
            </section>
          </Accordion>

          <section className="sf-work-filters sf-work-filters--expanded" aria-label="Work Arrangement" ref={expandedWorkRef}>
            <div className="sf-work-filters__title">
              <Icon name="business_center" />
              <span>Work Arrangement</span>
              {workBadge && <span className="sf-badge sf-badge--mint">{workBadge}</span>}
            </div>
            <label className="sf-check-row sf-check-row--work-filter">
              <input
                type="checkbox"
                checked={includeRemoteJobs}
                onChange={(event) => handleRemoteChange(event.target.checked)}
                disabled={!isSearchEnabled}
              />
              <span>Remote</span>
            </label>
            <label className="sf-check-row sf-check-row--work-filter">
              <input
                type="checkbox"
                checked={includeInPersonJobs}
                onChange={(event) => handleInPersonChange(event.target.checked)}
                disabled={!isSearchEnabled}
              />
              <span>In person</span>
            </label>
            <label className="sf-check-row sf-check-row--work-filter">
              <input
                type="checkbox"
                checked={includeHybridJobs}
                onChange={(event) => handleHybridChange(event.target.checked)}
                disabled={!isSearchEnabled}
              />
              <span>Hybrid</span>
            </label>
          </section>

          <div className="sf-work-filters--compact" ref={compactWorkRef}>
            <Accordion
              icon="business_center"
              title="Work Arrangement"
              badge={workBadge}
              badgeTone="mint"
              isOpen={openSections.work}
              onToggle={() => toggle('work')}
              panelWidth={280}
              disabled={!isSearchEnabled}
            >
              <label className="sf-check-row sf-check-row--work-filter">
                <input
                  type="checkbox"
                  checked={includeRemoteJobs}
                  onChange={(event) => handleRemoteChange(event.target.checked)}
                  disabled={!isSearchEnabled}
                />
                <span>Remote</span>
              </label>
              <label className="sf-check-row sf-check-row--work-filter">
                <input
                  type="checkbox"
                  checked={includeInPersonJobs}
                  onChange={(event) => handleInPersonChange(event.target.checked)}
                  disabled={!isSearchEnabled}
                />
                <span>In person</span>
              </label>
              <label className="sf-check-row sf-check-row--work-filter">
                <input
                  type="checkbox"
                  checked={includeHybridJobs}
                  onChange={(event) => handleHybridChange(event.target.checked)}
                  disabled={!isSearchEnabled}
                />
                <span>Hybrid</span>
              </label>
            </Accordion>
          </div>

          {/* The other sections: a 2-wide grid of small tiles when the sidebar is short of room (sf-sidebar--grid). */}
          <div className="sf-secondary" ref={secondaryRef}>
          {!useEmployerWeights && (
            <Accordion
              icon="school"
              title="Seniority"
              shortTitle="Seniority"
              tile={isGrid}
              badge={seniority ? SENIORITY_OPTIONS.find((option) => option.value === seniority)?.label : undefined}
              badgeTone="mint"
              isOpen={openSections.seniority}
              onToggle={() => toggle('seniority')}
              disabled={!isSearchEnabled}
            >
              <section className="sf-cause" aria-label="Seniority">
                <div className="sf-cause__head">
                  <div className="sf-cause__title">
                    <Icon name="school" />
                    <span>SENIORITY</span>
                  </div>
                  <button type="button" className="sf-cause__clear" onClick={() => onSeniorityChange(null)} disabled={seniority === null}>
                    Clear
                  </button>
                </div>
                <div className="sf-cause__list" role="radiogroup" aria-label="Job seniority">
                  {SENIORITY_OPTIONS.map((option) => {
                    const isSelected = seniority === option.value
                    return (
                      <button
                        key={option.value}
                        type="button"
                        className="sf-cause__row"
                        role="radio"
                        aria-checked={isSelected}
                        onClick={() => onSeniorityChange(isSelected ? null : option.value)}
                      >
                        <span className="sf-cause__box" aria-hidden="true">{isSelected && <Icon name="check" />}</span>
                        <span className="sf-cause__label">{option.label}</span>
                      </button>
                    )
                  })}
                </div>
                <p className="sf-seniority__note">From the role title or the posting; opportunities that don't say show only without this filter.</p>
              </section>
            </Accordion>
          )}

          <Accordion
            icon="volunteer_activism"
            title="Prioritize Cause"
            shortTitle="Cause"
            tile={isGrid}
            badge={selectedCategory ? '1 selected' : undefined}
            badgeTone="mint"
            isOpen={openSections.cause}
            onToggle={() => toggle('cause')}
            disabled={!isSearchEnabled}
          >
            <section className="sf-cause" aria-label="Prioritize cause">
              <div className="sf-cause__head">
                <div className="sf-cause__title">
                  <Icon name="volunteer_activism" />
                  <span>PRIORITIZE CAUSE</span>
                </div>
                <button
                  type="button"
                  className="sf-cause__clear"
                  onClick={() => onCategoryChange(null)}
                  disabled={selectedCategory === null}
                >
                  Clear
                </button>
              </div>
              <div className="sf-cause__list" role="group" aria-label="Employer impact causes">
                {EMPLOYER_IMPACT_CATEGORIES.map((category) => {
                  const isSelected = selectedCategory === category
                  const { symbol, tone } = EMPLOYER_IMPACT_CATEGORY_SYMBOLS[category]
                  return (
                    <button
                      key={category}
                      type="button"
                      className="sf-cause__row"
                      role="checkbox"
                      aria-checked={isSelected}
                      onClick={() => onCategoryChange(isSelected ? null : category)}
                    >
                      <span className="sf-cause__box" aria-hidden="true">{isSelected && <Icon name="check" />}</span>
                      <span className={`sf-cause__icon sf-cause__icon--${tone}`} aria-hidden="true"><Icon name={symbol} /></span>
                      <span className="sf-cause__label">{EMPLOYER_IMPACT_CATEGORY_LABELS[category]}</span>
                    </button>
                  )
                })}
              </div>
            </section>
          </Accordion>

          <Accordion
            icon="tune"
            title="Prioritize"
            shortTitle="Prioritize"
            tile={isGrid}
            badge={changedWeightCount > 0 ? `${changedWeightCount} set` : undefined}
            isOpen={openSections.weights}
            onToggle={() => toggle('weights')}
            panelClassName="sf-accordion__panel--weights"
            disabled={!isSearchEnabled}
          >
            <ScoreWeightSliders
              weights={scoreWeights}
              onChange={onScoreWeightsChange}
              hasResume={hasResume}
              hasLocation={hasLocation}
              mode={useEmployerWeights ? 'employers' : 'jobs'}
            />
          </Accordion>

          <Accordion
            icon="payments"
            title="Salary"
            shortTitle="Salary"
            tile={isGrid}
            badge={salaryBadge}
            isOpen={openSections.salary}
            onToggle={() => toggle('salary')}
            panelClassName="sf-accordion__panel--weights"
            disabled={!isSearchEnabled}
          >
            <SalaryPanel
              key={`${scoreWeights.salary}|${salaryBand?.minUsd ?? ''}|${salaryBand?.maxUsd ?? ''}|${salaryModel}`}
              model={salaryModel}
              onModelChange={onSalaryModelChange}
              weight={scoreWeights.salary}
              onWeightChange={(salary) => onScoreWeightsChange({ ...scoreWeights, salary })}
              band={salaryBand}
              onBandChange={onSalaryBandChange}
            />
          </Accordion>

          {availableTagColors.length > 0 && (
            <Accordion
              icon="label"
              title="Tags"
              shortTitle="Tags"
              tile={isGrid}
              badge={hideTagColors.length > 0 ? `${hideTagColors.length} hidden` : undefined}
              isOpen={openSections.tags}
              onToggle={() => toggle('tags')}
              disabled={!isSearchEnabled}
            >
              <div className="sf-tag-filter-list" role="group" aria-label="Hide jobs with tags">
                {availableTagColors.map((color) => {
                  const checked = hideTagColors.includes(color)
                  const nextColors = checked
                    ? hideTagColors.filter((value) => value !== color)
                    : [...hideTagColors, color]
                  return (
                    <label key={color} className="sf-check-row sf-tag-filter-row">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => onHideTagColorsChange(nextColors)}
                        disabled={!isSearchEnabled}
                      />
                      <span className={`sf-tag-filter-swatch sf-tag-filter-swatch--${color}`} />
                      <span>Hide {TAG_COLOR_LABELS[color]} tagged {activeRoute === 'companies' ? 'employers' : 'jobs'}</span>
                    </label>
                  )
                })}
              </div>
            </Accordion>
          )}

          {!useEmployerWeights && (
            <Accordion
              icon="handshake"
              title="Agencies & Job Boards"
              shortTitle="Agencies"
              tile={isGrid}
              badge={MIDDLEMAN_OPTIONS.find((option) => option.value === middlemen)?.badge}
              badgeTone="mint"
              isOpen={openSections.middlemen}
              onToggle={() => toggle('middlemen')}
              disabled={!isSearchEnabled}
            >
              <section className="sf-cause" aria-label="Staffing agencies and job boards">
                <div className="sf-cause__head">
                  <div className="sf-cause__title">
                    <Icon name="handshake" />
                    <span>AGENCIES &amp; JOB BOARDS</span>
                  </div>
                  <button type="button" className="sf-cause__clear" onClick={() => onMiddlemenChange('include')} disabled={middlemen === 'include'}>
                    Clear
                  </button>
                </div>
                <div className="sf-cause__list" role="radiogroup" aria-label="Jobs posted by staffing agencies and job boards">
                  {MIDDLEMAN_OPTIONS.map((option) => {
                    const isSelected = middlemen === option.value
                    return (
                      <button
                        key={option.value}
                        type="button"
                        className="sf-cause__row"
                        role="radio"
                        aria-checked={isSelected}
                        onClick={() => onMiddlemenChange(option.value)}
                      >
                        <span className="sf-cause__box" aria-hidden="true">{isSelected && <Icon name="check" />}</span>
                        <span className="sf-cause__label">{option.label}</span>
                      </button>
                    )
                  })}
                </div>
                <p className="sf-seniority__note">
                  Jobs marked Staffing agency or Job board: their ad names no other employer. A job whose ad names its employer is listed under that employer.
                </p>
              </section>
            </Accordion>
          )}

          </div>

          {searchDebugEnabled && (
            <label className="sf-select-row">
              <span>Prompt version</span>
              <select
                value={selectedPromptVersion}
                onChange={(event) => onPromptVersionChange(event.target.value)}
                disabled={!isSearchEnabled}
              >
                <option value="">All prompt versions</option>
                {promptVersions.map((version) => (
                  <option key={version} value={version}>{version}</option>
                ))}
              </select>
            </label>
          )}
        </section>
        </div>
      </div>

      <footer className="sf-sidebar__footer">
        <div className="sf-footer-meta">
          {/* The totals line (jobs, employers, sources) is at the page's bottom right (App.tsx site-totals, the owner's ask 2026-10-10). */}
          {hasTotals && (
            <>
              <span
                className="sf-footer-tag-cloud"
              >
                <button
                  type="button"
                  className="sf-footer-tag-cloud__link"
                  onClick={() => {
                    setIsTagCloudOpen((open) => !open)
                    onTagCloudOpen()
                  }}
                  aria-expanded={isTagCloudOpen}
                  aria-haspopup="dialog"
                >
                  Tag cloud
                </button>
                {isTagCloudOpen && (
                  <div className="sf-footer-tag-cloud__popover">
                    <TagCloudPanel entries={tagCloud} onWordClick={onTagCloudWordClick} />
                  </div>
                )}
              </span>
            </>
          )}
          {onOpenSitePage && (
            <>
              <a
                className="sf-footer-tag-cloud__link"
                href="/sources"
                onClick={(event) => {
                  event.preventDefault()
                  onOpenSitePage('sources')
                }}
              >
                Sources
              </a>
              <a
                className="sf-footer-tag-cloud__link"
                href="/contact"
                onClick={(event) => {
                  event.preventDefault()
                  onOpenSitePage('contact')
                }}
              >
                Contact
              </a>
              <a
                className="sf-footer-tag-cloud__link"
                href="/privacy"
                onClick={(event) => {
                  event.preventDefault()
                  onOpenSitePage('privacy')
                }}
              >
                Privacy
              </a>
              <a
                className="sf-footer-tag-cloud__link"
                href="/legal"
                onClick={(event) => {
                  event.preventDefault()
                  onOpenSitePage('legal')
                }}
              >
                Legal
              </a>
            </>
          )}
        </div>
      </footer>
    </aside>
    </>
  )
}
