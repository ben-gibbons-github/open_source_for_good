import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject, type UIEventHandler } from 'react'

const CLOSE_ANIMATION_MS = 220

interface SlideOverProps {
  isOpen: boolean
  onClose: () => void
  ariaLabel: string
  className?: string
  /** Rendered in the fixed top area. Receives a close function that plays the slide-out animation first. */
  header: (requestClose: () => void) => ReactNode
  footer?: (requestClose: () => void) => ReactNode
  children: ReactNode
  contentRef?: RefObject<HTMLDivElement | null>
  onContentScroll?: UIEventHandler<HTMLDivElement>
}

/** The open slide-over drawn on top: the highest z-index, then the last in the page. */
function topSlideOver(): Element | null {
  let top: Element | null = null
  let topZ = -Infinity
  for (const element of document.querySelectorAll('.slide-over')) {
    const z = Number(getComputedStyle(element).zIndex) || 0
    if (z >= topZ) {
      top = element
      topZ = z
    }
  }
  return top
}

/** Right-hand drawer with a blurred, dimmed backdrop. Slides in on mount and out before calling onClose. */
export default function SlideOver({
  isOpen,
  onClose,
  ariaLabel,
  className,
  header,
  footer,
  children,
  contentRef,
  onContentScroll,
}: SlideOverProps) {
  const [isClosing, setIsClosing] = useState(false)
  const onCloseRef = useRef(onClose)
  const rootRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    onCloseRef.current = onClose
  })

  // Every close path (Esc, backdrop, header/footer buttons) goes through here so the slide-out plays first.
  const requestClose = useCallback(() => setIsClosing(true), [])

  useEffect(() => {
    if (!isClosing) {
      return
    }
    const timer = window.setTimeout(() => {
      setIsClosing(false)
      onCloseRef.current()
    }, CLOSE_ANIMATION_MS)
    return () => window.clearTimeout(timer)
  }, [isClosing])

  useEffect(() => {
    if (!isOpen) {
      return
    }

    // Escape closes only the slide-over on top (a site page or scorecard tray over the job slide-in).
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && rootRef.current === topSlideOver()) {
        requestClose()
      }
    }

    const originalOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    document.addEventListener('keydown', onKeyDown)

    return () => {
      document.body.style.overflow = originalOverflow
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [isOpen, requestClose])

  if (!isOpen) {
    return null
  }

  return (
    <div
      ref={rootRef}
      className={`slide-over${isClosing ? ' slide-over--closing' : ''}`}
      onClick={requestClose}
      role="presentation"
    >
      <aside
        className={`slide-over__panel ${className ?? ''}`.trim()}
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={ariaLabel}
      >
        <div className="slide-over__header">{header(requestClose)}</div>
        <div className="slide-over__body" ref={contentRef} onScroll={onContentScroll}>{children}</div>
        {footer && <div className="slide-over__footer">{footer(requestClose)}</div>}
      </aside>
    </div>
  )
}
