// node --test client/src/scoreMatrixOrder.test.mjs (Node 23.6+ strips the module's types; the client has no test runner).
// The medal view's row order (scoreMatrixOrder.ts, 2026-10-25): the same rule as the server's MedalOrder.ts.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { earnsMedal, orderMedalRows, topPoints } from './scoreMatrixOrder.ts'

// A row whose chosen level earns `medal` (0 the Baseline, undefined not a medal); `tops` are its levels' points.
const row = (key, points, tops = [points], label = key, medal = undefined) => ({
  key, label, points,
  options: tops.map((p, i) => ({ points: p, ...(i === 0 ? { chosen: true, medal } : {}) })),
})

test('an earned medal comes first, then the highest points; the Baseline and findings after', () => {
  const ordered = orderMedalRows([
    row('finding', -2, [0, -2], 'finding', 0),
    row('baseline', 3, [0, 3], 'baseline', 0),
    row('gold', 4, [0, 4], 'gold', 3),
    row('bronze', 1, [0, 4], 'bronze', 1),
  ])
  assert.deepEqual(ordered.map((r) => r.key), ['gold', 'bronze', 'baseline', 'finding'])
})

test('a Baseline with more points does not rise above an earned medal', () => {
  const ordered = orderMedalRows([row('baseline_more', 1.33, [0, 1.33], 'a', 0), row('silver_less', 0.22, [0, 0.5], 'b', 2)])
  assert.deepEqual(ordered.map((r) => r.key), ['silver_less', 'baseline_more'])
  assert.equal(earnsMedal(ordered[0]), true)
})

test('a tie on points is broken by the ladder\'s top points, then the label, then the key', () => {
  const ordered = orderMedalRows([
    row('low_top', 2, [0, 2.5], 'x', 1),
    row('high_top', 2, [0, 9], 'x', 1),
    row('b_label', 2, [0, 9], 'Beta', 1),
    row('a_label', 2, [0, 9], 'Alpha', 1),
  ])
  assert.deepEqual(ordered.map((r) => r.key), ['a_label', 'b_label', 'high_top', 'low_top'])
})

test('points within rounding noise are a tie', () => {
  const ordered = orderMedalRows([row('x', 1 + 1e-12, [0, 1], 'x', 1), row('y', 1, [0, 1], 'y', 1)])
  assert.deepEqual(ordered.map((r) => r.key), ['x', 'y'])
})

test('the input is not changed and the top is the best option', () => {
  const rows = [row('a', 1, [1], 'a', 1), row('b', 2, [2], 'b', 1)]
  const ordered = orderMedalRows(rows)
  assert.deepEqual(rows.map((r) => r.key), ['a', 'b'])
  assert.deepEqual(ordered.map((r) => r.key), ['b', 'a'])
  assert.equal(topPoints({ options: [] }), 0)
})
