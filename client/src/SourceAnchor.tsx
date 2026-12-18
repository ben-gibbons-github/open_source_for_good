import type { FocusEventHandler, MouseEventHandler, ReactNode } from 'react'

/**
 * A citation's link, or, for a source stored without a web address (2026-11-06: 431 medal-era employers cite court-docket and news items kept
 * with a domain and title but no link), the same text without a link, so the citation still shows.
 */
export default function SourceAnchor({ url, children, className, title, onClick, onMouseEnter, onFocus, onBlur }: {
  url?: string
  children: ReactNode
  className?: string
  title?: string
  onClick?: MouseEventHandler<HTMLElement>
  onMouseEnter?: MouseEventHandler<HTMLElement>
  onFocus?: FocusEventHandler<HTMLElement>
  onBlur?: FocusEventHandler<HTMLElement>
}) {
  if (!url) return <span className={className} title={title} tabIndex={onFocus ? 0 : undefined} onClick={onClick} onMouseEnter={onMouseEnter} onFocus={onFocus} onBlur={onBlur}>{children}</span>
  return <a href={url} target="_blank" rel="noopener noreferrer" className={className} title={title} onClick={onClick} onMouseEnter={onMouseEnter} onFocus={onFocus} onBlur={onBlur}>{children}</a>
}
