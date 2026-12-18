// The warning in front of every salary control (the owner, 2026-10-15): "when the user starts to mess with salary for the
// first time, warn them that some salaries (and thus the score) are estimates. They must agree to proceed ... Once they
// agree, that agreement is stored in localstorage." Any control calls requestSalaryAgreement(then); SalaryAgreementHost
// (mounted once in App) shows the dialog.
import { useSyncExternalStore } from 'react'

const KEY = 'jobFinder_salaryEstimateWarningAgreed_v1'

function readAgreed(): boolean {
  try {
    return window.localStorage.getItem(KEY) === '1'
  } catch {
    return false
  }
}

let agreed = typeof window !== 'undefined' ? readAgreed() : false
let pending: (() => void) | null = null
let open = false
const listeners = new Set<() => void>()
const notify = () => listeners.forEach((listener) => listener())
const subscribe = (listener: () => void) => {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Whether this browser has agreed to the salary warning. */
export function useSalaryAgreed(): boolean {
  return useSyncExternalStore(subscribe, () => agreed, () => false)
}

/** Runs `then` now if the visitor has agreed, else after they agree in the dialog (never if they decline). */
export function requestSalaryAgreement(then: () => void): void {
  if (agreed) {
    then()
    return
  }
  pending = then
  open = true
  notify()
}

export function agree() {
  agreed = true
  try {
    window.localStorage.setItem(KEY, '1')
  } catch {
    // Private window: the agreement lasts this visit only.
  }
  open = false
  const then = pending
  pending = null
  notify()
  then?.()
}

export function decline() {
  open = false
  pending = null
  notify()
}

/** Whether the dialog is showing (SalaryAgreementHost). */
export function useSalaryAgreementOpen(): boolean {
  return useSyncExternalStore(subscribe, () => open, () => false)
}
