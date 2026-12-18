import type { CSSProperties } from 'react'

interface IconProps {
  /** Material Symbols Outlined glyph name, e.g. "search". */
  name: string
  filled?: boolean
  className?: string
  style?: CSSProperties
}

/** Thin wrapper over the Material Symbols font loaded in index.html. */
export default function Icon({ name, filled = false, className, style }: IconProps) {
  return (
    <span
      className={['icon', filled ? 'icon--filled' : '', className ?? ''].filter(Boolean).join(' ')}
      style={style}
      aria-hidden="true"
    >
      {name}
    </span>
  )
}
