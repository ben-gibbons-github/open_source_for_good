/**
 * The order of the medal view's rows (the owner, 2026-10-25: "we show the highest impact medals at the top of the medal view").
 *
 * One rule, for every score's tab (on the Impact tab, the Impact points; on the others, their own points):
 *   1. earned first: a row whose chosen level holds a medal above the Baseline (`medal` > 0) comes before every row that
 *      earns no medal here (the Baseline, a size, a finding, a list). A medal the employer didn't earn never sits above one it did.
 *   2. then the points the employer's level earns for this question, descending (the row's own `points`: its chosen answer's
 *      share, or the layer's points for it). Findings (negative points) come last of all.
 *   3. then the top points of the ladder, descending (the most the question's best level earns): the tie-break on points.
 *   4. then the label, A to Z, and the key, so the order is the same on every run.
 * (Step 1 is the decision of 2026-10-25: on points alone a Baseline can earn more than a Silver elsewhere, because a
 * Baseline's share is what its answer adds to the score; the owner sees earned medals first. Flip step 1 to change it.)
 *
 * The server sorts every tray it sends (CompanyScorecard.scorecardMatrix), so the payload is in this order; the medal view
 * sorts with the same rule (client/src/scoreMatrixOrder.ts, tested by client/src/scoreMatrixOrder.test.mjs) and the dev
 * start checks a sample of real trays (MedalViewGuardrails.ts). Changing this rule means changing all three.
 */

/** The fields the order reads: a row's label and key, its points, and each level's points, medal and whether it is the chosen one. */
export interface OrderableOption {
  points: number
  chosen?: boolean
  medal?: number
}

export interface OrderableRow {
  key: string
  label: string
  points: number
  options: ReadonlyArray<OrderableOption>
}

const EPSILON = 1e-9

/** The ladder's top points: the most any of the row's levels earns (0 for a row with no levels). */
export function topPoints(row: Pick<OrderableRow, 'options'>): number {
  return row.options.reduce((top, option) => Math.max(top, option.points), 0)
}

function compareNumbers(a: number, b: number): number {
  if (Math.abs(a - b) <= EPSILON) return 0
  return a > b ? -1 : 1
}

function compareText(a: string, b: string): number {
  if (a === b) return 0
  return a < b ? -1 : 1
}

/** Whether the employer's level for this question holds a medal above the Baseline (a chosen level with `medal` > 0). */
export function earnsMedal(row: Pick<OrderableRow, 'options'>): boolean {
  return row.options.some((option) => option.chosen === true && (option.medal ?? 0) > 0)
}

/** Negative when `a` comes before `b` in the medal view. */
export function compareMedalRows(a: OrderableRow, b: OrderableRow): number {
  const earned = Number(earnsMedal(b)) - Number(earnsMedal(a))
  return earned
    || compareNumbers(a.points, b.points)
    || compareNumbers(topPoints(a), topPoints(b))
    || compareText(a.label, b.label)
    || compareText(a.key, b.key)
}

/** The rows in the medal view's order (a new array; the input is not changed). */
export function orderedRows<T extends OrderableRow>(rows: readonly T[]): T[] {
  return [...rows].sort(compareMedalRows)
}

/** The first pair of neighbours out of order, or undefined when the rows are in the medal view's order. */
export function firstMisordered<T extends OrderableRow>(rows: readonly T[]): [T, T] | undefined {
  for (let i = 1; i < rows.length; i += 1) {
    if (compareMedalRows(rows[i - 1], rows[i]) > 0) return [rows[i - 1], rows[i]]
  }
  return undefined
}
