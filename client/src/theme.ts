import { useSyncExternalStore } from 'react'

// Light or dark (a visitor's ask, 2026-10-08), light by default (the owner's call, the same day). The choice stays in this
// browser; "system" follows the device's setting.
// index.html applies it before the page draws (so a dark page never flashes white), from the same key; the dark colours
// themselves come from scripts/darkTheme.ts, under :root[data-theme='dark'].

export type ThemeChoice = 'system' | 'light' | 'dark'

const THEME_KEY = 'jsfg.theme'
const DARK_QUERY = '(prefers-color-scheme: dark)'

function readTheme(): ThemeChoice {
  try {
    const saved = localStorage.getItem(THEME_KEY)
    if (saved === 'system' || saved === 'dark') return saved
  } catch {
    // Storage blocked: light.
  }
  return 'light'
}

let theme: ThemeChoice = typeof window === 'undefined' ? 'light' : readTheme()
const listeners = new Set<() => void>()

function isDark(choice: ThemeChoice): boolean {
  if (choice !== 'system') return choice === 'dark'
  return typeof window !== 'undefined' && 'matchMedia' in window && window.matchMedia(DARK_QUERY).matches
}

/** Sets <html data-theme> (and the browser bar's colour) to the theme in force. */
export function applyTheme(choice: ThemeChoice = theme): void {
  if (typeof document === 'undefined') return
  const dark = isDark(choice)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#1b2221' : '#faf8ff')
}

export function setTheme(next: ThemeChoice): void {
  theme = next
  try {
    if (next === 'light') localStorage.removeItem(THEME_KEY)
    else localStorage.setItem(THEME_KEY, next)
  } catch {
    // Not saved (private window): it still applies until the page closes.
  }
  applyTheme(next)
  for (const listener of listeners) listener()
}

// "system" follows the device when it switches (at dusk, for many).
if (typeof window !== 'undefined' && 'matchMedia' in window) {
  window.matchMedia(DARK_QUERY).addEventListener?.('change', () => {
    if (theme === 'system') applyTheme('system')
  })
}

/** The visitor's theme choice; components re-render when it changes. */
export function useTheme(): ThemeChoice {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => { listeners.delete(listener) } },
    () => theme,
    () => 'light' as ThemeChoice,
  )
}
