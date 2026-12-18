import { createElement, type ButtonHTMLAttributes, type MouseEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useAnchoredPopover } from './useAnchoredPopover'
import './HoverTip.css'

/**
 * A small tooltip on a badge, label or pill (hover, focus or tap): drawn over the page rather than inside its card, so
 * no card clips or covers it and the card's text colours don't leak into it; above the element, below when there's no
 * room, and kept on screen. An element that does something when clicked closes its tip as it does it.
 */
export default function HoverTip({ as = 'span', tip, tipClassName, children, onClick, ...anchorProps }: Omit<ButtonHTMLAttributes<HTMLElement>, 'children'> & {
  as?: 'span' | 'button'
  tip: ReactNode
  /** A variant of the tip's look (e.g. hover-tip--wide). */
  tipClassName?: string
  children: ReactNode
}) {
  const { open, anchorRef, popoverRef, style, anchorHandlers, close } = useAnchoredPopover<HTMLElement>({ above: true })
  const anchor = createElement(as, {
    ...anchorProps,
    ...anchorHandlers,
    ref: anchorRef,
    onBlur: close,
    onClick: onClick && ((event: MouseEvent<HTMLElement>) => {
      close()
      onClick(event)
    }),
  }, children)
  return (
    <>
      {anchor}
      {open && createPortal(
        <div ref={popoverRef} role="tooltip" className={`hover-tip${tipClassName ? ` ${tipClassName}` : ''}`} style={style}>
          {tip}
        </div>,
        document.body,
      )}
    </>
  )
}
