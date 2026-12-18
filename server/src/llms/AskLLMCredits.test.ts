import { afterEach, describe, expect, it, vi } from 'vitest'
import { askGeminiNoSearch, askGeminiWithSearch, GeminiCreditsExhaustedError, isGeminiCreditsExhausted } from './AskLLM.js'

afterEach(() => {
	vi.unstubAllGlobals()
	vi.restoreAllMocks()
})

describe('Gemini prepaid credits running out', () => {
	it('stops every later request for the rest of the server run', async () => {
		vi.spyOn(console, 'log').mockImplementation(() => undefined)
		vi.spyOn(console, 'error').mockImplementation(() => undefined)
		const depleted = JSON.stringify({ error: { code: 402, message: 'Your prepayment credits are depleted. Please go to AI Studio.', status: 'RESOURCE_EXHAUSTED' } })
		const fetchMock = vi.fn(async () => new Response(depleted, { status: 402 }))
		vi.stubGlobal('fetch', fetchMock)

		expect(isGeminiCreditsExhausted()).toBe(false)
		await expect(askGeminiWithSearch(['Who is Acme?'], { apiKey: 'test', skipCacheRead: true, requestDelayMs: 0 })).rejects.toBeInstanceOf(GeminiCreditsExhaustedError)
		expect(isGeminiCreditsExhausted()).toBe(true)
		expect(fetchMock).toHaveBeenCalledTimes(1)

		await expect(askGeminiWithSearch(['Who is Globex?'], { apiKey: 'test', skipCacheRead: true, requestDelayMs: 0 })).rejects.toBeInstanceOf(GeminiCreditsExhaustedError)
		await expect(askGeminiNoSearch(['Classify Initech'], { apiKey: 'test', skipCacheRead: true, requestDelayMs: 0 })).rejects.toBeInstanceOf(GeminiCreditsExhaustedError)
		expect(fetchMock).toHaveBeenCalledTimes(1)
	})
})
