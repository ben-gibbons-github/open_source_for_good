/**
 * The medal view's row order (the owner, 2026-10-25: "we show the highest impact medals at the top of the medal view"). The
 * same rule as the server's server/src/searching/scorecard/MedalOrder.ts, which sorts every tray it sends: a row whose chosen
 * level holds a medal above the Baseline first; then the points the level earns, descending; then the ladder's top points,
 * descending; then the label, then the key. The client sorts with it too, so the view stays in this order whatever the
 * payload held. Tested by scoreMatrixOrder.test.mjs.
 */
export interface OrderableMedalOption {
  points: number
  chosen?: boolean
  medal?: number
}

export interface OrderableMedalRow {
  key: string
  label: string
  points: number
  options: ReadonlyArray<OrderableMedalOption>
}

const EPSILON = 1e-9

/** The most any of a row's levels earns (0 for a row with no levels). */
export function topPoints(row: Pick<OrderableMedalRow, 'options'>): number {
  return row.options.reduce((top, option) => Math.max(top, option.points), 0)
}

/** Whether the employer's level for this question holds a medal above the Baseline (a chosen level with `medal` > 0). */
export function earnsMedal(row: Pick<OrderableMedalRow, 'options'>): boolean {
  return row.options.some((option) => option.chosen === true && (option.medal ?? 0) > 0)
}

function compareNumbers(a: number, b: number): number {
  if (Math.abs(a - b) <= EPSILON) return 0
  return a > b ? -1 : 1
}

function compareText(a: string, b: string): number {
  if (a === b) return 0
  return a < b ? -1 : 1
}

/** Negative when `a` comes before `b`. */
export function compareMedalRows(a: OrderableMedalRow, b: OrderableMedalRow): number {
  const earned = Number(earnsMedal(b)) - Number(earnsMedal(a))
  return earned
    || compareNumbers(a.points, b.points)
    || compareNumbers(topPoints(a), topPoints(b))
    || compareText(a.label, b.label)
    || compareText(a.key, b.key)
}

/** The rows in the medal view's order (a new array). */
export function orderMedalRows<T extends OrderableMedalRow>(rows: readonly T[]): T[] {
  return [...rows].sort(compareMedalRows)
}
