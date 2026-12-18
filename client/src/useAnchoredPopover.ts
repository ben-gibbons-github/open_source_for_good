import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

const CLOSE_DELAY_MS = 180
const GAP = 6
const EDGE = 8

/**
 * A popover anchored to an element: opens on hover or focus, stays while the pointer is over it, pins on click (for
 * touch), closes on Escape (without closing the drawer around it), an outside tap or scrolling away; placed below the
 * anchor (above with `above`), on the other side when there's no room, kept on screen and following the anchor as the
 * page scrolls.
 */
export function useAnchoredPopover<A extends HTMLElement>({ above: preferAbove = false }: { above?: boolean } = {}) {
  const [open, setOpen] = useState(false)
  const [pinned, setPinned] = useState(false)
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null)
  const anchorRef = useRef<A | null>(null)
  const popoverRef = useRef<HTMLDivElement | null>(null)
  const closeTimer = useRef<number | null>(null)

  const cancelClose = () => {
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    closeTimer.current = null
  }
  const close = useCallback(() => {
    cancelClose()
    setOpen(false)
    setPinned(false)
  }, [])
  const closeSoon = () => {
    if (pinned) return
    cancelClose()
    closeTimer.current = window.setTimeout(() => setOpen(false), CLOSE_DELAY_MS)
  }
  const show = () => {
    cancelClose()
    setOpen(true)
  }
  const togglePinned = () => {
    if (pinned) close()
    else {
      setOpen(true)
      setPinned(true)
    }
  }

  const place = useCallback(() => {
    const anchor = anchorRef.current
    if (!anchor) return
    const rect = anchor.getBoundingClientRect()
    const popover = popoverRef.current
    // Measured at its CSS height: a cap from an earlier placement is set here, outside React's style.
    if (popover) popover.style.maxHeight = ''
    const width = popover?.offsetWidth ?? 300
    const height = popover?.offsetHeight ?? 0
    const left = Math.min(Math.max(EDGE, rect.left + rect.width / 2 - width / 2), window.innerWidth - width - EDGE)
    const below = rect.bottom + GAP
    const roomBelow = window.innerHeight - EDGE - below
    const roomAbove = rect.top - GAP - EDGE
    const fitsBelow = height <= roomBelow
    const fitsAbove = height <= roomAbove
    const above = preferAbove ? fitsAbove || (!fitsBelow && roomAbove > roomBelow) : !fitsBelow && (fitsAbove || roomAbove > roomBelow)
    // Fits neither side: the side with more room, shorter (it scrolls), so its end stays on screen.
    const shown = fitsBelow || fitsAbove || !popover ? height : Math.max(roomAbove, roomBelow)
    if (shown < height && popover) popover.style.maxHeight = `${shown}px`
    setPosition({ top: above ? rect.top - GAP - shown : below, left })
  }, [preferAbove])

  useLayoutEffect(() => {
    if (open) place()
  }, [open, place])

  useEffect(() => {
    if (!open) return
    const onScroll = (event: Event) => {
      // Its own scrolling doesn't move it (placing it again would undo the scroll).
      if (event.target instanceof Node && popoverRef.current?.contains(event.target)) return
      place()
    }
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (!anchorRef.current?.contains(target) && !popoverRef.current?.contains(target)) close()
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        close()
      }
    }
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', onScroll)
    document.addEventListener('pointerdown', onPointerDown)
    window.addEventListener('keydown', onKeyDown, true)
    return () => {
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', onScroll)
      document.removeEventListener('pointerdown', onPointerDown)
      window.removeEventListener('keydown', onKeyDown, true)
    }
  }, [open, place, close])

  useEffect(() => cancelClose, [])

  return {
    open, anchorRef, popoverRef, close, togglePinned,
    /** Re-place once the popover's content has changed size (e.g. after loading). */
    place,
    style: position ? { top: position.top, left: position.left } : { visibility: 'hidden' as const },
    anchorHandlers: { onMouseEnter: show, onMouseLeave: closeSoon, onFocus: show },
    popoverHandlers: { onMouseEnter: cancelClose, onMouseLeave: closeSoon },
  }
}
