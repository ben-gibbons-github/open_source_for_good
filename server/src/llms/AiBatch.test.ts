import { readFileSync, rmSync } from 'node:fs'
import path from 'node:path'
import { afterAll, describe, expect, it, vi } from 'vitest'

const queueDir = vi.hoisted(() => {
  const dir = `${process.env.TMPDIR ?? '/tmp'}/ai-batch-test-${process.pid}-${Date.now()}`
  process.env.AI_BATCH_DIR = dir
  process.env.AI_BATCH_QUEUE_MAX = '2'
  return dir
})

const store = await import('./LlmBatchRequestStore.js')
const results = await import('./AiBatchResults.js')
const { getCacheDb } = await import('../database/connection.js')
const { readLlmAnswer } = await import('../database/CacheDatabase.js')

const LOCAL_ID = `test-${process.pid}-${Date.now()}`

afterAll(() => {
  rmSync(queueDir, { recursive: true, force: true })
  getCacheDb().prepare('DELETE FROM ai_batch_items WHERE local_id = ?').run(LOCAL_ID)
  getCacheDb().prepare("DELETE FROM llm_answer_cache WHERE question LIKE 'ai-batch-test-%'").run()
})

describe('AI batch queue', () => {
  it('writes the requests the server wants answered, one JSON line each, with each task’s settings', async () => {
    store.registerAiBatchTask('company-ai', { model: 'gemini-test', systemInstruction: 'Output JSON only.', googleSearch: true })
    const request = (key: string, prompt = `About ${key}`) => ({ task: 'company-ai' as const, key, employerName: key, promptVersion: '7.0', prompt })
    const queued = () => readFileSync(path.join(queueDir, 'queue.jsonl'), 'utf8').trim().split('\n').map((line) => JSON.parse(line))
    // The first two (AI_BATCH_QUEUE_MAX) with a key.
    store.replaceAiBatchRequests('company-ai', [request('acme'), request(''), request('zeta'), request('omega')])
    // Someone asks for an employer: its request is kept through the next pass; an applied answer drops a request.
    store.queueAiBatchRequest(request('small co'))
    store.dropAiBatchRequest('company-ai', 'zeta')
    await store.flushAiBatchQueue()
    expect(queued()).toEqual([request('acme'), { ...request('small co'), asked: true }])

    store.replaceAiBatchRequests('company-ai', [request('omega'), request('small co', 'About small co, again'), request('acme'), request('beta')])
    await store.flushAiBatchQueue()
    expect(queued()).toEqual([{ ...request('small co', 'About small co, again'), asked: true }, request('omega'), request('acme')])
    const manifest = JSON.parse(readFileSync(path.join(queueDir, 'manifest.json'), 'utf8'))
    expect(manifest).toMatchObject({ requests: 3, tasks: { 'company-ai': { model: 'gemini-test', googleSearch: true } } })
  })
})

describe('AI batch answers', () => {
  it('applies answers once through their task’s handler, recording what could not be used', () => {
    results.ensureAiBatchTables()
    const insert = getCacheDb().prepare(`INSERT INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms)
      VALUES (?, 'employer-classification', ?, ?, '3.0', ?, ?, ?)`)
    insert.run(LOCAL_ID, 'good co', 'Good Co', 'ai-batch-test-good', '{"ok":true}', 1)
    insert.run(LOCAL_ID, 'bad co', 'Bad Co', 'ai-batch-test-bad', 'not json', 2)
    const seen: string[] = []
    results.registerAiBatchAnswerHandler('employer-classification', (answer) => {
      seen.push(answer.employerName)
      return answer.answer.startsWith('{') ? null : 'unparseable answer'
    })

    expect(results.applyAiBatchAnswers()).toMatchObject({ applied: 1, failed: 1 })
    expect(seen).toEqual(expect.arrayContaining(['Good Co', 'Bad Co']))
    const rows = getCacheDb().prepare('SELECT key, applied_at_ms, apply_error FROM ai_batch_items WHERE local_id = ? ORDER BY key').all(LOCAL_ID) as Array<{ key: string; applied_at_ms: number; apply_error: string | null }>
    expect(rows.map((row) => [row.key, row.applied_at_ms > 0, row.apply_error])).toEqual([['bad co', true, 'unparseable answer'], ['good co', true, null]])
    // The used answer is also a cached answer for the same question.
    expect(readLlmAnswer('ai-batch-test-good', '3.0')).toBe('{"ok":true}')
    // Nothing is applied twice.
    seen.length = 0
    results.applyAiBatchAnswers()
    expect(seen).toEqual([])
  })
})
