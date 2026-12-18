import { useCallback, useEffect, useState } from 'react'

// The Sources, Contact, Privacy and Legal pages open over the app at /sources, /contact, /privacy and /legal
// (/sources is the address our crawler's User-Agent points to); this follows the address bar and the back button.

export type SitePage = 'sources' | 'contact' | 'privacy' | 'legal'

const PAGE_PATHS: Record<SitePage, string> = { sources: '/sources', contact: '/contact', privacy: '/privacy', legal: '/legal' }

function pageFromPath(pathname: string): SitePage | null {
  const path = pathname.replace(/\/+$/, '')
  return (Object.keys(PAGE_PATHS) as SitePage[]).find((page) => PAGE_PATHS[page] === path) ?? null
}

/** Opens a site page from anywhere (a component without the hook): goes to its address and tells useSitePage. */
export function openSitePage(page: SitePage): void {
  if (pageFromPath(window.location.pathname) !== page) {
    window.history.pushState(null, '', `${PAGE_PATHS[page]}${window.location.hash}`)
  }
  window.dispatchEvent(new PopStateEvent('popstate'))
}

/** Which site page is open, following the address bar (/sources, /contact, /privacy, /legal) and the back button. */
export function useSitePage(): { page: SitePage | null; open: (page: SitePage) => void; close: () => void } {
  const [page, setPage] = useState<SitePage | null>(() => (typeof window === 'undefined' ? null : pageFromPath(window.location.pathname)))

  useEffect(() => {
    const onPopState = () => setPage(pageFromPath(window.location.pathname))
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  const open = useCallback((next: SitePage) => {
    if (pageFromPath(window.location.pathname) !== next) {
      window.history.pushState(null, '', `${PAGE_PATHS[next]}${window.location.hash}`)
    }
    setPage(next)
  }, [])

  const close = useCallback(() => {
    if (pageFromPath(window.location.pathname)) window.history.pushState(null, '', `/${window.location.hash}`)
    setPage(null)
  }, [])

  return { page, open, close }
}
