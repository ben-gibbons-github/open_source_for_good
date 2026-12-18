// node --test client/src/resumeLanguage.test.mjs (Node 23.6+ strips the module's types; the client has no test runner).
// The non-English résumé note (resumeLanguage.ts, 2026-10-18), on the résumé yardsticks themselves.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { nonEnglishLanguage, resumeLanguageNotice } from './resumeLanguage.ts'

const tools = new URL('../../python/experiments/tools/', import.meta.url)
const read = (name) => JSON.parse(readFileSync(new URL(`resume_eval_resumes_${name}.json`, tools), 'utf8'))

test('no English yardstick résumé gets the note (v3, v4, long, and their PDF reads)', () => {
  for (const name of ['v3', 'v4', 'long', 'v3pdf', 'longpdf']) {
    const flagged = read(name).filter((r) => nonEnglishLanguage(r.text))
    assert.deepEqual(flagged.map((r) => r.id), [], name)
  }
})

test('the hand-translated résumés get it; mixed-language, keyword-only and every other weird shape do not', () => {
  const weird = [...read('weird_dev'), ...read('weird_sealed')]
  for (const r of weird) {
    const expected = r.shape.startsWith('foreign_') ? r.shape.slice('foreign_'.length) : ''
    assert.equal(nonEnglishLanguage(r.text), expected, r.id)
  }
})

test('short or empty text gets no note', () => {
  assert.equal(resumeLanguageNotice(''), '')
  assert.equal(resumeLanguageNotice('Técnica de laboratorio'), '')
})
