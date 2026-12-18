// node --test client/src/pdfColumns.test.mjs (Node 23.6+ strips the module's types; the client has no test runner).
// The PDF reader's column reading (pdfColumns.ts, 2026-10-17 night; agent/resume-improver-log.md round 7).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { columnOrder, pageText } from './pdfColumns.ts'

const item = (str, x, y, width = str.length * 5) => ({ str, transform: [10, 0, 0, 10, x, y], width, height: 10, hasEOL: false })

/** A sidebar at x 40 and a main column at x 215, drawn row by row as a design tool does. */
function twoColumns() {
  const side = ['SKILLS', 'ADP Workforce Now', 'Paychex Flex', 'UKG/Kronos', 'EDUCATION', 'A.A.S. Accounting', 'Technical college']
  const main = ['OBJECTIVE', 'Payroll specialist running multi-state payroll for', 'a larger employer.', 'EXPERIENCE', 'Payroll Specialist, a manufacturer', '- Process weekly payroll for 7 states', '- Audit timecards from Kronos', '- Reconcile payroll to the ledger']
  const items = [item('Jennifer Kowalczyk', 40, 770)]
  for (let row = 0; row < main.length; row += 1) {
    if (side[row]) items.push(item(side[row], 40, 740 - row * 12))
    items.push(item(main[row], 215, 740 - row * 12))
  }
  return items
}

test('a two-column page reads the main column first, then the sidebar, the name across the top first', () => {
  const lines = pageText(twoColumns()).split('\n')
  assert.deepEqual(lines.slice(0, 3), ['Jennifer Kowalczyk', 'OBJECTIVE', 'Payroll specialist running multi-state payroll for'])
  assert.ok(lines.indexOf('SKILLS') > lines.indexOf('- Reconcile payroll to the ledger'))
  assert.ok(!lines.some((line) => line.includes('ADP Workforce Now Payroll')))
})

test('without columns (the switch off) it reads as before, rows interleaved', () => {
  assert.ok(pageText(twoColumns(), false).split('\n').includes('SKILLS OBJECTIVE'))
})

test('single-column text drawn word by word, ragged at the right, is read as it is drawn', () => {
  const words = 'Zookeeper with six years caring for primates and large carnivores at an accredited zoo and I do the daily husbandry the training and the record keeping'.split(' ')
  const items = []
  for (let row = 0; row < 14; row += 1) {
    let x = 50
    const count = 9 + (row * 7) % 5
    for (let k = 0; k < count; k += 1) {
      const word = words[(row * 3 + k) % words.length]
      items.push(item(word, x, 740 - row * 12, word.length * 6))
      x += (word.length + 1) * 6
    }
  }
  assert.deepEqual(columnOrder(items), items)
})

test('a table row of dates at the right is not a column: too little of the text', () => {
  const items = []
  for (let row = 0; row < 8; row += 1) {
    items.push(item(`Payroll Specialist at a manufacturing company with many sites and staff ${row}`, 50, 740 - row * 24, 330))
    items.push(item('2020 - 2024', 480, 740 - row * 24, 50))
    items.push(item('- Processed weekly and biweekly payroll for hourly and salaried staff across seven states', 50, 728 - row * 24, 450))
  }
  assert.deepEqual(columnOrder(items), items)
})
