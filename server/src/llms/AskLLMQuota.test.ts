import { afterEach, describe, expect, it, vi } from 'vitest'
import { askGeminiNoSearch } from './AskLLM.js'

const originalPause = process.env.GEMINI_QUOTA_PAUSE_MINUTES
const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`

afterEach(() => {
	if (originalPause === undefined) delete process.env.GEMINI_QUOTA_PAUSE_MINUTES
	else process.env.GEMINI_QUOTA_PAUSE_MINUTES = originalPause
	vi.unstubAllGlobals()
	vi.restoreAllMocks()
})

const answer = (text: string) => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text }] } }] }), { status: 200 })
// The free tier's "out of quota" answer: no retry hint.
const outOfQuota = () => new Response(JSON.stringify({ error: {
	code: 429,
	message: 'You exceeded your current quota, please check your plan and billing details.',
	status: 'RESOURCE_EXHAUSTED',
	details: [{ '@type': 'type.googleapis.com/google.rpc.Help', links: [{ url: 'https://ai.google.dev/gemini-api/docs/rate-limits' }] }],
} }), { status: 429 })
// A per-minute limit: Gemini says when to retry.
const rateLimited = () => new Response(JSON.stringify({ error: {
	code: 429,
	message: 'You exceeded your current quota. Quota exceeded for metric: generate_content_free_tier_requests, limit: 10',
	status: 'RESOURCE_EXHAUSTED',
	details: [{ '@type': 'type.googleapis.com/google.rpc.RetryInfo', retryDelay: '0.01s' }],
} }), { status: 429 })

describe('Gemini running out of quota', () => {
	it('pauses AI requests and tries again, without giving up the request', async () => {
		process.env.GEMINI_QUOTA_PAUSE_MINUTES = String(40 / 60_000) // 40ms
		vi.spyOn(console, 'log').mockImplementation(() => undefined)
		const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
		const responses = [outOfQuota(), outOfQuota(), outOfQuota(), outOfQuota(), answer('Nonprofit')]
		const fetchMock = vi.fn(async () => responses.shift() ?? answer('unused'))
		vi.stubGlobal('fetch', fetchMock)

		const started = Date.now()
		const [result] = await askGeminiNoSearch([`Classify Acme ${runId}`], { apiKey: 'test', skipCacheRead: true, requestDelayMs: 0, retryDelayMs: 1 })
		expect(result.answer).toBe('Nonprofit')
		// Four pauses: more than the two retries a request normally gets.
		expect(fetchMock).toHaveBeenCalledTimes(5)
		expect(Date.now() - started).toBeGreaterThanOrEqual(4 * 40 - 10)
		expect(warn.mock.calls.filter(([line]) => String(line).includes('pausing all AI requests'))).toHaveLength(4)
	})

	it('still gives up on a short rate limit after its retries', async () => {
		process.env.GEMINI_QUOTA_PAUSE_MINUTES = '10'
		vi.spyOn(console, 'log').mockImplementation(() => undefined)
		const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
		const fetchMock = vi.fn(async () => rateLimited())
		vi.stubGlobal('fetch', fetchMock)

		await expect(askGeminiNoSearch([`Classify Globex ${runId}`], { apiKey: 'test', skipCacheRead: true, requestDelayMs: 0, retryDelayMs: 1 }))
			.rejects.toThrow('Gemini request failed (429)')
		expect(fetchMock).toHaveBeenCalledTimes(4)
		expect(warn).not.toHaveBeenCalled()
	})
})
