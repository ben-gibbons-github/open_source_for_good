import { useCallback, useState } from 'react'

/**
 * Open/close state that a parent can optionally drive (e.g. "open this popover from elsewhere
 * on the page") while defaulting to ordinary internal state when the parent doesn't care.
 * Mirrors the isExpanded/onExpandedChange pattern used by DailyScoreHud.
 */
export function useControllableOpen(
  isOpenProp: boolean | undefined,
  onOpenChange: ((open: boolean) => void) | undefined,
): [boolean, (next: boolean) => void] {
  const [internalOpen, setInternalOpen] = useState(false)
  const isControlled = isOpenProp !== undefined
  const isOpen = isControlled ? isOpenProp : internalOpen

  const setIsOpen = useCallback((next: boolean) => {
    if (!isControlled) {
      setInternalOpen(next)
    }
    onOpenChange?.(next)
  }, [isControlled, onOpenChange])

  return [isOpen, setIsOpen]
}
