import { readFileSync, rmSync } from 'node:fs'
import path from 'node:path'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'

const queueDir = vi.hoisted(() => {
  const dir = `${process.env.TMPDIR ?? '/tmp'}/prompt-switch-test-${process.pid}-${Date.now()}`
  process.env.AI_BATCH_DIR = dir
  return dir
})

const store = await import('../../llms/LlmBatchRequestStore.js')
const { normalizePromptVersionFilter } = await import('../searchMain/helpers.js')

afterAll(() => rmSync(queueDir, { recursive: true, force: true }))
afterEach(() => {
  delete process.env.SEARCH_PROMPT_VERSION_FILTER
})

describe('prompt-version switches', () => {
  it('limits search results to SEARCH_PROMPT_VERSION_FILTER unless the search picks a version itself', () => {
    expect(normalizePromptVersionFilter('')).toBe('')
    process.env.SEARCH_PROMPT_VERSION_FILTER = '8.0'
    expect(normalizePromptVersionFilter('')).toBe('8.0')
    expect(normalizePromptVersionFilter(undefined)).toBe('8.0')
    expect(normalizePromptVersionFilter(' 7.0 ')).toBe('7.0')
  })

  it('drops queued requests written for another prompt version', async () => {
    const request = (key: string, promptVersion: string) => ({ task: 'company-ai' as const, key, employerName: key, promptVersion, prompt: `About ${key}` })
    store.replaceAiBatchRequests('company-ai', [request('old co', '7.0'), request('new co', '8.0')])
    store.queueAiBatchRequest(request('asked co', '7.0'))
    expect(store.dropAiBatchRequestsOfOtherVersions('company-ai', '8.0')).toBe(2)
    await store.flushAiBatchQueue()
    const queued = readFileSync(path.join(queueDir, 'queue.jsonl'), 'utf8').trim().split('\n').map((line) => JSON.parse(line).key)
    expect(queued).toEqual(['new co'])
  })
})
