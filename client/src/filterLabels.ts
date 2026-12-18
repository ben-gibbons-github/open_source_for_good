// The sidebar's filter choices in words, shared with the search bar's modifier chips (App.tsx).
import type { CompanyTagColor, MiddlemanFilter } from './ClientSaveLoad'

/** The staffing agency and job board filter's choices (a visitor's ask, 2026-10-08), in the job tile badge's words. */
export const MIDDLEMAN_OPTIONS: Array<{ value: MiddlemanFilter; label: string; badge?: string }> = [
  { value: 'include', label: 'Show them' },
  { value: 'exclude', label: 'Hide them', badge: 'Hidden' },
  { value: 'only', label: 'Show only them', badge: 'Only' },
]

export const TAG_COLOR_LABELS: Record<CompanyTagColor, string> = {
  red: 'Red',
  orange: 'Orange',
  yellow: 'Yellow',
  green: 'Green',
  blue: 'Blue',
  purple: 'Purple',
}

/**
 * The work arrangement filter in words when it isn't the default (every arrangement), for the sidebar's badge and the search
 * bar's chip (the owner's ask, 2026-10-10): "Remote only" when one is on, "No hybrid" when one is off.
 */
export function workArrangementLabel(remote: boolean, inPerson: boolean, hybrid: boolean): string | undefined {
  const arrangements = [
    { name: 'remote', on: remote },
    { name: 'in person', on: inPerson },
    { name: 'hybrid', on: hybrid },
  ]
  const on = arrangements.filter((arrangement) => arrangement.on)
  const off = arrangements.filter((arrangement) => !arrangement.on)
  if (off.length === 0 || on.length === 0) return undefined
  const label = on.length === 1 ? `${on[0].name} only` : `No ${off[0].name}`
  return label.charAt(0).toUpperCase() + label.slice(1)
}
