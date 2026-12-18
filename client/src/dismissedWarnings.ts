import { useCallback, useState } from 'react'

/**
 * Dev warnings the visitor closed (the owner, 2026-11-03: "make the warning popups closeable"). A closed warning stays closed for
 * the browser session, keyed to a signature of what it says: when the signature changes (a different set of failing checks) it
 * comes back. Browser storage may be blocked, so every read and write is guarded and the warning still closes for the page's life.
 */
export function useDismissed(key: string, signature: string): [boolean, () => void] {
  const storageKey = `dismissed-warning:${key}`
  const read = () => {
    try {
      return window.sessionStorage.getItem(storageKey) === signature
    } catch {
      return false
    }
  }
  const [closedSignature, setClosedSignature] = useState<string | null>(() => (read() ? signature : null))
  const close = useCallback(() => {
    setClosedSignature(signature)
    try {
      window.sessionStorage.setItem(storageKey, signature)
    } catch {
      /* storage blocked: closed for this page load only */
    }
  }, [signature, storageKey])
  return [closedSignature === signature, close]
}
