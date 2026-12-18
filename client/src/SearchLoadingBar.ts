import { createElement, useEffect, useMemo, useState } from 'react'

interface SearchLoadingBarProps {
  isVisible: boolean
  hasSearchLocation: boolean
  hasSearchResume: boolean
  /** No longer shown (2026-10-18: the owner had the counts, the estimate and the "Searching" ping removed); kept so callers needn't change. */
  candidateCount?: number
}

function buildSearchStatusLines(hasSearchLocation: boolean, hasSearchResume: boolean): string[] {
  return [
    'Filtering jobs by query',
    hasSearchLocation ? 'Geocoding user coordinates' : 'Preparing global search scope',
    hasSearchLocation ? 'Excluding jobs outside user country' : 'Keeping worldwide candidates in scope',
    'Geocoding job coordinates',
    hasSearchResume ? 'Resume based matching (Resume, Impact)' : 'Your priorities (Impact, QoL)',
    'Ranking highest compatibility scores',
  ]
}

const GHOST_TILE_COUNT = 3
const GHOST_LINES = [
  ['search-loading-ghost__line--title', 'search-loading-ghost__line--company', 'search-loading-ghost__line--wide', 'search-loading-ghost__line--medium', 'search-loading-ghost__line--body-wide', 'search-loading-ghost__line--body-medium', 'search-loading-ghost__line--tag'],
  ['search-loading-ghost__line--title-long', 'search-loading-ghost__line--company-short', 'search-loading-ghost__line--wide', 'search-loading-ghost__line--short', 'search-loading-ghost__line--body-wide', 'search-loading-ghost__line--body-short', 'search-loading-ghost__line--tag-long'],
  ['search-loading-ghost__line--title', 'search-loading-ghost__line--company', 'search-loading-ghost__line--wide', 'search-loading-ghost__line--medium', 'search-loading-ghost__line--body-wide', 'search-loading-ghost__line--body-short', 'search-loading-ghost__line--tag-medium'],
]

export default function SearchLoadingBar({ isVisible, hasSearchLocation, hasSearchResume }: SearchLoadingBarProps) {
  const steps = useMemo(
    () => buildSearchStatusLines(hasSearchLocation, hasSearchResume),
    [hasSearchLocation, hasSearchResume],
  )

  const [visibleStepCount, setVisibleStepCount] = useState(1)
  const [progressPercent, setProgressPercent] = useState(20)

  useEffect(() => {
    if (!isVisible) {
      setVisibleStepCount(1)
      setProgressPercent(20)
      return
    }

    setVisibleStepCount(1)
    setProgressPercent(20)

    const intervalMs = 3000
    const currentInterval = window.setInterval(() => {
      setVisibleStepCount((previous) => Math.min(steps.length, previous + 1))
      setProgressPercent((previous) => Math.min(100, previous + 20))
    }, intervalMs)

    return () => {
      window.clearInterval(currentInterval)
    }
  }, [isVisible, steps.length])

  if (!isVisible) {
    return null
  }

  const visibleSteps = steps.slice(0, visibleStepCount)
  const fillWidth = `${progressPercent}%`
  const activeStepIndex = Math.min(steps.length - 1, visibleStepCount)

  return createElement(
    'div',
    { className: 'search-loading-wrap', 'aria-live': 'polite', 'aria-label': 'Searching jobs' },
    createElement(
      'section',
      { className: 'search-loading' },
      createElement(
        'div',
        { className: 'search-loading__top' },
        createElement(
          'div',
          { className: 'search-loading__title-wrap' },
          createElement('span', { className: 'search-loading__pulse-dot', 'aria-hidden': 'true' }),
          createElement('h2', { className: 'search-loading__label' }, 'Searching for the best jobs...'),
        ),
      ),
      createElement(
        'div',
        { className: 'search-loading__track' },
        createElement('div', { className: 'search-loading__bar', style: { width: fillWidth } }),
      ),
      createElement(
        'div',
        { className: 'search-loading__status-grid' },
        steps.map((status, index) => {
          const state = index < visibleSteps.length ? 'done' : index === activeStepIndex ? 'active' : 'pending'
          return createElement(
            'div',
            { key: `${status}-${index}`, className: `search-loading__status-line search-loading__status-line--${state}` },
            createElement('span', { className: 'search-loading__status-icon', 'aria-hidden': 'true' }),
            createElement('span', null, status),
          )
        }),
      ),
    ),
    createElement(
      'div',
      { className: 'search-loading-ghost-grid', 'aria-hidden': 'true' },
      Array.from({ length: GHOST_TILE_COUNT }).map((_, tileIndex) =>
        createElement(
          'article',
          { key: `ghost-${tileIndex}`, className: 'search-loading-ghost' },
          createElement(
            'div',
            { className: 'search-loading-ghost__head' },
            createElement('span', { className: `search-loading-ghost__line ${GHOST_LINES[tileIndex][0]}` }),
            createElement('span', { className: 'search-loading-ghost__actions' }, createElement('span'), createElement('span')),
          ),
          GHOST_LINES[tileIndex].slice(1, 7).map((lineClass, lineIndex) =>
            createElement('span', { key: `${tileIndex}-${lineIndex}`, className: `search-loading-ghost__line ${lineClass}` }),
          ),
          createElement('span', { className: 'search-loading-ghost__rule' }),
          createElement(
            'div',
            { className: 'search-loading-ghost__score-row' },
            createElement('span', { className: 'search-loading-ghost__line search-loading-ghost__line--score-label' }),
            createElement('span', { className: 'search-loading-ghost__line search-loading-ghost__line--score-total' }),
          ),
          createElement(
            'div',
            { className: 'search-loading-ghost__pills' },
            createElement('span'),
            createElement('span'),
            createElement('span'),
            createElement('span'),
          ),
          createElement('span', { className: 'search-loading-ghost__line search-loading-ghost__line--posted' }),
          createElement('span', { className: 'search-loading-ghost__dot' }),
        ),
      ),
    ),
  )
}
