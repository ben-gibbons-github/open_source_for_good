import { useEffect, useRef, useState } from 'react'
import { useControllableOpen } from './useControllableOpen'
import { socket } from './socket'
import Icon from './Icon'
import './TopbarPopovers.css'
import { suggestionsFor, type Anchor } from './locationSuggestions'

interface LocationOption {
  value: string
  displayLabel: string
  country?: string
  state?: string
  label?: string
  lat?: number
  lng?: number
}

interface LocationPopoverProps {
  /** Free-text location sent to the server. Empty means "Global Remote" (no location bias). */
  locationText: string
  onSelectLocation: (locationText: string) => void
  includeRemoteJobs: boolean
  includeInPersonJobs: boolean
  onIncludeRemoteJobsChange: (value: boolean) => void
  onIncludeInPersonJobsChange: (value: boolean) => void
  /** Lets a parent open this popover (e.g. from a "Set Location" prompt elsewhere on the page). */
  isOpen?: boolean
  onOpenChange?: (open: boolean) => void
  /** false greys the trigger out and disables it (e.g. outside Jobs, where location doesn't apply). */
  isEnabled?: boolean
}

const SEARCH_DEBOUNCE_MS = 300

/** The place each location text resolved to (text -> anchor; '' is the visitor's own place), kept for the page's life. */
const ANCHORS = new Map<string, Anchor | null>()

type DetectState = { status: 'idle' } | { status: 'detecting' } | { status: 'error'; message: string }

interface NominatimAddress {
  city?: string
  town?: string
  village?: string
  county?: string
  state?: string
  country?: string
}

interface LocationChooserProps {
  locationText: string
  onSelectLocation: (locationText: string) => void
  includeRemoteJobs: boolean
  includeInPersonJobs: boolean
  onIncludeRemoteJobsChange: (value: boolean) => void
  onIncludeInPersonJobsChange: (value: boolean) => void
  /** Called after a place is chosen (a popover or a sidebar section closes itself). */
  onChosen?: () => void
  /**
   * 'sidebar': the compact flyout of the sidebar's Location section, in the other sidebar sections' style (a visitor's
   * ask, 2026-10-08: "a unique smaller popover that matches the other popovers in that UI side left bar"); remote and in
   * person stay with Work Arrangement just below it.
   */
  variant?: 'popover' | 'sidebar'
}


/**
 * Choosing where to search: a place search, the browser's location, popular places, and whether to include remote and in
 * person jobs. It sits in the sidebar's Filters & preferences with the other filters (a visitor's ask, 2026-10-08: "move
 * this to where the other preference settings are"); LocationPopover wraps the same chooser in a popover.
 */
export function LocationChooser({
  locationText,
  onSelectLocation,
  includeRemoteJobs,
  includeInPersonJobs,
  onIncludeRemoteJobsChange,
  onIncludeInPersonJobsChange,
  onChosen,
  variant = 'popover',
}: LocationChooserProps) {
  const [query, setQuery] = useState('')
  // The suggestions follow the chosen place, or, with none chosen, the visitor's own place when the browser already allows it (round 14, 2026-12-11).
  const [anchor, setAnchor] = useState<Anchor | null>(null)
  useEffect(() => {
    let cancelled = false
    const text = locationText.trim()
    const known = ANCHORS.get(text)
    if (known !== undefined) {
      setAnchor(known)
      return
    }
    const remember = (next: Anchor | null) => {
      ANCHORS.set(text, next)
      if (!cancelled) setAnchor(next)
    }
    if (text) {
      socket.emit('locations:search', { query: text }, (response: { options?: LocationOption[] }) => {
        const first = (response?.options ?? []).find((option) => typeof option.lat === 'number' && typeof option.lng === 'number')
        remember(first ? { city: (first.label || first.displayLabel).split(',')[0], region: first.state, country: first.country, lat: first.lat as number, lng: first.lng as number } : null)
      })
    } else if ('geolocation' in navigator && navigator.permissions) {
      navigator.permissions.query({ name: 'geolocation' }).then((status) => {
        if (status.state !== 'granted') {
          setAnchor(null)
          return
        }
        navigator.geolocation.getCurrentPosition(async (position) => {
          try {
            const { latitude, longitude } = position.coords
            const response = await fetch(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&lat=${latitude}&lon=${longitude}`)
            const address = ((await response.json()) as { address?: NominatimAddress }).address ?? {}
            remember({ city: address.city || address.town || address.village || address.county || '', region: address.state, country: address.country, lat: latitude, lng: longitude })
          } catch {
            remember(null)
          }
        }, () => setAnchor(null), { timeout: 10000 })
      }).catch(() => setAnchor(null))
    } else {
      setAnchor(null)
    }
    return () => { cancelled = true }
  }, [locationText])
  const suggested = suggestionsFor(anchor)
  const [options, setOptions] = useState<LocationOption[]>([])
  const [isSearching, setIsSearching] = useState(false)
  const [detectState, setDetectState] = useState<DetectState>({ status: 'idle' })
  const debounceTimerRef = useRef<number | null>(null)
  const requestIdRef = useRef(0)

  useEffect(() => () => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current)
    }
  }, [])

  const choose = (value: string) => {
    onSelectLocation(value)
    onChosen?.()
  }

  const handleQueryChange = (value: string) => {
    setQuery(value)
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current)
      debounceTimerRef.current = null
    }
    requestIdRef.current += 1

    if (value.trim().length < 2) {
      setOptions([])
      setIsSearching(false)
      return
    }

    setIsSearching(true)
    const requestId = requestIdRef.current
    debounceTimerRef.current = window.setTimeout(() => {
      socket.emit(
        'locations:search',
        { query: value },
        (response: { options?: LocationOption[]; error?: string }) => {
          if (requestId !== requestIdRef.current) {
            return
          }
          setOptions(response?.error ? [] : response?.options ?? [])
          setIsSearching(false)
        },
      )
    }, SEARCH_DEBOUNCE_MS)
  }

  const detectCurrentLocation = () => {
    if (!('geolocation' in navigator)) {
      setDetectState({ status: 'error', message: 'Location is not available in this browser.' })
      return
    }
    setDetectState({ status: 'detecting' })
    navigator.geolocation.getCurrentPosition(
      async (position) => {
        try {
          const { latitude, longitude } = position.coords
          const response = await fetch(
            `https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&lat=${latitude}&lon=${longitude}`,
          )
          const data = (await response.json()) as { address?: NominatimAddress }
          const address = data.address ?? {}
          const place = address.city || address.town || address.village || address.county
          const text = [place, address.state, address.country].filter(Boolean).join(', ')
          if (!text) {
            throw new Error('No place name found')
          }
          choose(text)
        } catch {
          setDetectState({ status: 'error', message: "Couldn't work out where you are. Try searching instead." })
        }
      },
      (error) => {
        setDetectState({
          status: 'error',
          message: error.code === error.PERMISSION_DENIED ? 'Location permission was denied.' : "Couldn't detect your location.",
        })
      },
      { timeout: 10000 },
    )
  }

  const hasQuery = query.trim().length >= 2
  const detectSubtitle = detectState.status === 'detecting'
    ? 'Detecting your location…'
    : detectState.status === 'error'
      ? detectState.message
      : "Uses your browser's location"
  // The place services' licences ask for credit where their data shows (Open-Meteo: CC BY 4.0; OpenStreetMap: ODbL).
  const credit = (
    <>
      Places from <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo</a>,{' '}
      <a href="https://www.zippopotam.us/" target="_blank" rel="noopener noreferrer">Zippopotam.us</a> and{' '}
      <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a>
    </>
  )

  if (variant === 'sidebar') {
    const current = locationText.trim().toLowerCase()
    const rows: Array<{ key: string; icon: string; label: string; detail?: string; value: string }> = hasQuery
      ? options.map((option) => ({ key: option.value, icon: 'location_on', label: option.displayLabel,
        detail: option.country ? `${option.state ? `${option.state}, ` : ''}${option.country}` : undefined, value: option.displayLabel }))
      : suggested.map((preset) => ({ key: preset.label, icon: preset.icon, label: preset.label, detail: preset.qualifier, value: preset.value }))
    return (
      <section className="sf-cause sf-loc" aria-label="Location">
        <div className="sf-cause__head">
          <div className="sf-cause__title">
            <Icon name="public" />
            <span>LOCATION</span>
          </div>
          <button type="button" className="sf-cause__clear" onClick={() => choose('')} disabled={!current}>
            Clear
          </button>
        </div>
        <label className="sf-loc__search">
          <Icon name="search" />
          <input
            type="text"
            value={query}
            onChange={(event) => handleQueryChange(event.target.value)}
            placeholder="City, state or country…"
            autoComplete="off"
            autoFocus
          />
          {isSearching && <Icon name="progress_activity" className="tp-spin" />}
        </label>
        <button type="button" className="sf-cause__row sf-loc__detect" onClick={detectCurrentLocation} disabled={detectState.status === 'detecting'}>
          <Icon name="near_me" />
          <span className="sf-cause__label">{detectState.status === 'idle' ? 'Use current location' : detectSubtitle}</span>
        </button>
        <div className="sf-cause__list sf-loc__list" role="radiogroup" aria-label={hasQuery ? 'Location results' : 'Suggested locations'}>
          {rows.map((row) => {
            const isSelected = row.value.toLowerCase() === current
            return (
              <button key={row.key} type="button" className="sf-cause__row" role="radio" aria-checked={isSelected} onClick={() => choose(row.value)}>
                <span className="sf-cause__box" aria-hidden="true">{isSelected && <Icon name="check" />}</span>
                <span className="sf-cause__label">
                  {row.label}
                  {row.detail && <span className="sf-loc__detail"> · {row.detail}</span>}
                </span>
              </button>
            )
          })}
          {hasQuery && !isSearching && options.length === 0 && <p className="sf-seniority__note">No matching places.</p>}
        </div>
        <p className="sf-seniority__note sf-loc__credit">{credit}</p>
      </section>
    )
  }

  return (
    <>
      <label className="tp-search">
        <Icon name="search" />
        <input
          type="text"
          value={query}
          onChange={(event) => handleQueryChange(event.target.value)}
          placeholder="Search city, state, or country…"
          autoComplete="off"
          autoFocus
        />
        {isSearching && <Icon name="progress_activity" className="tp-spin" />}
      </label>

      <button
        type="button"
        className={`tp-detect${detectState.status === 'error' ? ' tp-detect--error' : ''}`}
        onClick={detectCurrentLocation}
        disabled={detectState.status === 'detecting'}
      >
        <span className="tp-detect__icon"><Icon name="near_me" /></span>
        <span className="tp-detect__text">
          <strong>Use current location</strong>
          <span>{detectSubtitle}</span>
        </span>
      </button>

      {hasQuery ? (
        <>
          <p className="tp-eyebrow">Search results</p>
          <div className="tp-list" role="listbox" aria-label="Location results">
            {options.map((option) => (
              <button
                key={option.value}
                type="button"
                className="tp-item"
                role="option"
                aria-selected={option.displayLabel === locationText}
                onClick={() => choose(option.displayLabel)}
              >
                <Icon name="location_on" />
                <span className="tp-item__text">
                  <strong>{option.displayLabel}</strong>
                  {option.country && (
                    <span>{option.state ? `${option.state}, ` : ''}{option.country}</span>
                  )}
                </span>
              </button>
            ))}
            {!isSearching && options.length === 0 && <p className="tp-empty">No matching places.</p>}
          </div>
        </>
      ) : (
        <>
          <p className="tp-eyebrow">{anchor ? 'Near your place' : 'Suggestions'}</p>
          <div className="tp-list" role="listbox" aria-label="Suggested locations">
            {suggested.map((preset) => {
              const isSelected = preset.value.toLowerCase() === locationText.trim().toLowerCase()
              return (
                <button
                  key={preset.label}
                  type="button"
                  className={`tp-item${isSelected ? ' tp-item--selected' : ''}`}
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => choose(preset.value)}
                >
                  <Icon name={preset.icon} />
                  <span className="tp-item__line">
                    <strong>{preset.label}</strong>
                    {preset.qualifier && <span>{preset.qualifier}</span>}
                  </span>
                </button>
              )
            })}
          </div>
        </>
      )}

      <label className="tp-check">
        <input
          type="checkbox"
          checked={includeRemoteJobs}
          onChange={(event) => onIncludeRemoteJobsChange(event.target.checked)}
        />
        <span>Include remote opportunities</span>
      </label>

      <label className="tp-check">
        <input
          type="checkbox"
          checked={includeInPersonJobs}
          onChange={(event) => onIncludeInPersonJobsChange(event.target.checked)}
        />
        <span>Include in-person opportunities</span>
      </label>

      <p className="tp-credit">{credit}</p>
    </>
  )
}

export default function LocationPopover({
  locationText,
  onSelectLocation,
  includeRemoteJobs,
  includeInPersonJobs,
  onIncludeRemoteJobsChange,
  onIncludeInPersonJobsChange,
  isOpen: isOpenProp,
  onOpenChange,
  isEnabled = true,
}: LocationPopoverProps) {
  const [isOpen, setIsOpen] = useControllableOpen(isOpenProp, onOpenChange)
  const containerRef = useRef<HTMLDivElement | null>(null)

  const currentLabel = locationText.trim() || 'Global Remote'

  useEffect(() => {
    if (!isOpen) {
      return
    }
    const onPointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [isOpen, setIsOpen])

  const close = () => setIsOpen(false)

  return (
    <div className="tp" ref={containerRef}>
      <button
        type="button"
        className={`tp-trigger tp-trigger--location${isOpen ? ' tp-trigger--open' : ''}`}
        onClick={() => isEnabled && (isOpen ? close() : setIsOpen(true))}
        disabled={!isEnabled}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        title={isEnabled ? currentLabel : 'Location only applies to Jobs'}
      >
        <Icon name="public" className="tp-trigger__icon" />
        <span className="tp-trigger__label">{currentLabel}</span>
        <Icon name="expand_more" className="tp-trigger__chevron" />
      </button>

      {isOpen && (
        <div className="tp-popover tp-popover--location" role="dialog" aria-label="Choose location">
          <LocationChooser
            locationText={locationText}
            onSelectLocation={onSelectLocation}
            includeRemoteJobs={includeRemoteJobs}
            includeInPersonJobs={includeInPersonJobs}
            onIncludeRemoteJobsChange={onIncludeRemoteJobsChange}
            onIncludeInPersonJobsChange={onIncludeInPersonJobsChange}
            onChosen={close}
          />
        </div>
      )}
    </div>
  )
}
