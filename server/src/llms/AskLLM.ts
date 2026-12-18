type GeminiPart = { text: string }
import 'dotenv/config'
import { getCachedAnswer, LEGACY_PROMPT_VERSION, setCachedAnswer } from './LLMCache.js'

type GeminiContent = {
	role: 'user' | 'model'
	parts: GeminiPart[]
}

interface GeminiApiResponse {
	candidates?: Array<{
		content?: {
			parts?: Array<{ text?: string }>
		}
	}>
}

export interface AskLLMOptions {
	apiKey?: string
	model?: string
	systemInstruction?: string
	requestTimeoutMs?: number
	requestDelayMs?: number
	maxRetries?: number
	retryDelayMs?: number
	promptVersion?: string
	/** Ask the model even if this question has a cached answer; the new answer replaces it. */
	skipCacheRead?: boolean
	/** JSON mode (askGeminiNoSearch): the answer is JSON of this shape (Gemini's responseSchema). */
	responseSchema?: Record<string, unknown>
	/** Sampling temperature (askGeminiNoSearch); unset leaves the model's default (1.0 for Gemini). */
	temperature?: number
	/** Log each question and answer in full outside production (default true); long prompts can turn it off. */
	logExchange?: boolean
}

export interface AskLLMAnswer {
	question: string
	answer: string
}

// Read Gemini API key from environment.
const GEMINI_API_KEY = process.env.GEMINI_API_KEY ?? ''
/**
 * The model every AI pass uses, live or batch (the batch manifest names it too): the lite model unless
 * GEMINI_MODEL in .env names another.
 */
export const DEFAULT_GEMINI_MODEL = process.env.GEMINI_MODEL?.trim() || 'gemini-3.5-flash-lite'
const DEFAULT_REQUEST_TIMEOUT_MS = 30_000
const DEFAULT_REQUEST_DELAY_MS = 1_000
const DEFAULT_MAX_RETRIES = 2
const DEFAULT_RETRY_DELAY_MS = 1_500
const MAX_SERVER_HINT_COOLDOWN_MS = 5 * 60_000
// Out of quota (the free tier's daily limit, or a 429 with no retry hint): every AI request waits this
// long, then tries again. GEMINI_QUOTA_PAUSE_MINUTES overrides it.
const DEFAULT_QUOTA_PAUSE_MS = 10 * 60_000
const IS_PRODUCTION = process.env.NODE_ENV === 'production'

let requestQueueTail: Promise<void> = Promise.resolve()
let lastRequestStartedAt = 0
let cooldownUntil = 0
let creditsExhausted = false

/** Gemini said the project's prepaid credits are used up: nothing succeeds until they're topped up. */
export class GeminiCreditsExhaustedError extends Error {}

/**
 * Whether Gemini's prepaid credits ran out during this server run. Once they have, no request is
 * sent again until the server restarts, and the AI queues stop.
 */
export function isGeminiCreditsExhausted(): boolean {
	return creditsExhausted
}

function isCreditsExhaustedResponse(status: number, body: string): boolean {
	return status === 402 || /prepayment credits are depleted/i.test(body)
}

function creditsExhaustedError(body = ''): GeminiCreditsExhaustedError {
	if (!creditsExhausted) {
		creditsExhausted = true
		console.error(
			'[AskLLM] Gemini prepayment credits are depleted (402). No more AI requests are sent until the server restarts; top up at https://ai.studio/projects.'
		)
	}
	return new GeminiCreditsExhaustedError(`Gemini request failed (402): ${body || 'prepayment credits are depleted (stopped for this server run)'}`)
}

function quotaPauseMs(): number {
	const minutes = Number(process.env.GEMINI_QUOTA_PAUSE_MINUTES)
	return Number.isFinite(minutes) && minutes > 0 ? minutes * 60_000 : DEFAULT_QUOTA_PAUSE_MS
}

/**
 * Sets the shared cooldown for a 429. Returns true when Gemini is out of quota (the whole AI
 * pipeline pauses, and the request waits rather than using up its retries); false for a short
 * rate limit, which waits as long as Gemini's retry hint says.
 */
function pauseForRateLimit(errorText: string, retryDelayMs: number): boolean {
	const retryAfterMs = parseRetryDelayFromGeminiError(errorText)
	const outOfQuota = /per_?day|PerDay/i.test(errorText)
		|| (retryAfterMs === 0 && /exceeded your current quota|RESOURCE_EXHAUSTED/i.test(errorText))
	if (!outOfQuota) {
		cooldownUntil = Math.max(cooldownUntil, Date.now() + Math.min(MAX_SERVER_HINT_COOLDOWN_MS, Math.max(retryAfterMs, retryDelayMs)))
		return false
	}
	const pauseMs = quotaPauseMs()
	if (cooldownUntil <= Date.now()) {
		const until = new Date(Date.now() + pauseMs).toLocaleTimeString()
		console.warn(`[AskLLM] Gemini quota exceeded (429); pausing all AI requests for ${Math.round(pauseMs / 60_000)} minute(s), until ${until}.`)
	}
	cooldownUntil = Math.max(cooldownUntil, Date.now() + pauseMs)
	return true
}

function sleep(ms: number): Promise<void> {
	return new Promise((resolve) => setTimeout(resolve, ms))
}

function enqueueGeminiRequest<T>(task: () => Promise<T>): Promise<T> {
	const run = requestQueueTail.then(task, task)
	requestQueueTail = run.then(() => undefined, () => undefined)
	return run
}

function parseRetryDelayMs(retryDelay: string): number {
	const value = retryDelay.trim().toLowerCase()
	const match = value.match(/^([0-9]+(?:\.[0-9]+)?)\s*(ms|s)$/)
	if (!match) {
		return 0
	}

	const amount = Number(match[1])
	if (!Number.isFinite(amount) || amount <= 0) {
		return 0
	}

	return match[2] === 's' ? Math.round(amount * 1000) : Math.round(amount)
}

function parseRetryDelayFromGeminiError(errorText: string): number {
	try {
		const parsed = JSON.parse(errorText) as {
			error?: {
				details?: Array<{ '@type'?: string; retryDelay?: string }>
			}
		}

		const details = parsed.error?.details ?? []
		for (const detail of details) {
			if (typeof detail.retryDelay === 'string') {
				return parseRetryDelayMs(detail.retryDelay)
			}
		}
	} catch {
		return 0
	}

	return 0
}

function isRetriableNetworkError(error: unknown): boolean {
	if (!(error instanceof Error)) {
		return false
	}

	const text = `${error.message} ${(error as { cause?: unknown }).cause ?? ''}`.toLowerCase()
	return (
		text.includes('fetch failed') ||
		text.includes('econnreset') ||
		text.includes('etimedout') ||
		text.includes('econnrefused')
	)
}

async function waitForRequestDelay(delayMs: number): Promise<void> {
	const elapsed = Date.now() - lastRequestStartedAt
	if (lastRequestStartedAt > 0 && elapsed < delayMs) {
		await sleep(delayMs - elapsed)
	}
	lastRequestStartedAt = Date.now()
}

async function fetchWithTimeout(
	url: string,
	init: RequestInit,
	timeoutMs: number
): Promise<Response> {
	const controller = new AbortController()
	const timeout = setTimeout(() => controller.abort(), timeoutMs)

	try {
		return await fetch(url, {
			...init,
			signal: controller.signal
		})
	} catch (error) {
		if (error instanceof Error && error.name === 'AbortError') {
			throw new Error(`Gemini request timed out after ${timeoutMs}ms`)
		}
		throw error
	} finally {
		clearTimeout(timeout)
	}
}

/**
 * Ask Gemini one or more questions with Google Search enabled.
 * Questions are asked sequentially so later questions can follow up on earlier answers.
 */
export async function askGeminiWithSearch(
	questions: string[],
	options: AskLLMOptions = {}
): Promise<AskLLMAnswer[]> {
	if (questions.length === 0) {
		return []
	}

	const apiKey = options.apiKey ?? GEMINI_API_KEY
	console.log(`Using Gemini model "${options.model ?? DEFAULT_GEMINI_MODEL}" with search tool enabled.`)
	if (!apiKey) {
		throw new Error('Missing Gemini API key. Set GEMINI_API_KEY or pass options.apiKey.')
	}
	if (creditsExhausted) {
		throw creditsExhaustedError()
	}

	const model = options.model ?? DEFAULT_GEMINI_MODEL
	const requestTimeoutMs = options.requestTimeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS
	const requestDelayMs = options.requestDelayMs ?? DEFAULT_REQUEST_DELAY_MS
	const maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES
	const retryDelayMs = options.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS
	const promptVersion = options.promptVersion?.trim() || LEGACY_PROMPT_VERSION
	const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`

	const answers: AskLLMAnswer[] = []
	const history: GeminiContent[] = []

	for (const rawQuestion of questions) {
		const question = rawQuestion.trim()
		if (!question) {
			continue
		}

		const cachedAnswer = options.skipCacheRead ? null : await getCachedAnswer(question, promptVersion)
		if (cachedAnswer) {
			answers.push({ question, answer: cachedAnswer })
			history.push({ role: 'user', parts: [{ text: question }] })
			history.push({ role: 'model', parts: [{ text: cachedAnswer }] })
			continue
		}

		history.push({ role: 'user', parts: [{ text: question }] })

		const body: {
			contents: GeminiContent[]
			tools: Array<{ google_search: Record<string, never> }>
			systemInstruction?: { parts: GeminiPart[] }
		} = {
			contents: history,
			tools: [{ google_search: {} }]
		}

		if (options.systemInstruction?.trim()) {
			body.systemInstruction = {
				parts: [{ text: options.systemInstruction.trim() }]
			}
		}

		const response = await enqueueGeminiRequest(async () => {
			let attempt = 0

			while (true) {
				attempt += 1
				// Requests queued before the credits ran out don't go out either.
				if (creditsExhausted) {
					throw creditsExhaustedError()
				}

				if (cooldownUntil > Date.now()) {
					await sleep(cooldownUntil - Date.now())
				}

				await waitForRequestDelay(requestDelayMs)

				try {
					const res = await fetchWithTimeout(
						endpoint,
						{
							method: 'POST',
							headers: { 'Content-Type': 'application/json' },
							body: JSON.stringify(body)
						},
						requestTimeoutMs
					)

					if (res.status === 429) {
						const errorText = await res.text()
						if (isCreditsExhaustedResponse(res.status, errorText)) {
							throw creditsExhaustedError(errorText)
						}
						if (pauseForRateLimit(errorText, retryDelayMs)) {
							// Waiting out a quota pause doesn't use up a retry.
							attempt -= 1
							continue
						}

						if (attempt <= maxRetries + 1) {
							continue
						}

						throw new Error(`Gemini request failed (429): ${errorText}`)
					}

					return res
				} catch (error) {
					if (attempt <= maxRetries + 1 && isRetriableNetworkError(error)) {
						await sleep(retryDelayMs * attempt)
						continue
					}
					throw error
				}
			}
		})

		if (!response.ok) {
			const errorText = await response.text()
			if (isCreditsExhaustedResponse(response.status, errorText)) {
				throw creditsExhaustedError(errorText)
			}
			throw new Error(`Gemini request failed (${response.status}): ${errorText}`)
		}

		const data = (await response.json()) as GeminiApiResponse
		const answer =
			data.candidates?.[0]?.content?.parts
				?.map((part) => part.text ?? '')
				.join('\n')
				.trim() ?? ''

		if (!answer) {
			throw new Error('Gemini returned an empty response.')
		}

		if (!IS_PRODUCTION) {
			console.log(`Gemini response for question "${question}": ${answer}`)
		}
		answers.push({ question, answer })
		await setCachedAnswer(question, answer, promptVersion)
		history.push({ role: 'model', parts: [{ text: answer }] })
	}

	return answers
}

/**
 * Ask Gemini one or more questions without Google Search enabled.
 * Questions are asked sequentially so later questions can follow up on earlier answers.
 */
export async function askGeminiNoSearch(
	questions: string[],
	options: AskLLMOptions = {}
): Promise<AskLLMAnswer[]> {
	if (questions.length === 0) {
		return []
	}

	const apiKey = options.apiKey ?? GEMINI_API_KEY
	console.log(`Using Gemini model "${options.model ?? DEFAULT_GEMINI_MODEL}" without search tool.`)
	if (!apiKey) {
		throw new Error('Missing Gemini API key. Set GEMINI_API_KEY or pass options.apiKey.')
	}
	if (creditsExhausted) {
		throw creditsExhaustedError()
	}

	const model = options.model ?? DEFAULT_GEMINI_MODEL
	const requestTimeoutMs = options.requestTimeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS
	const requestDelayMs = options.requestDelayMs ?? DEFAULT_REQUEST_DELAY_MS
	const maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES
	const retryDelayMs = options.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS
	const promptVersion = options.promptVersion?.trim() || LEGACY_PROMPT_VERSION
	const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`

	const answers: AskLLMAnswer[] = []
	const history: GeminiContent[] = []

	for (const rawQuestion of questions) {
		const question = rawQuestion.trim()
		if (!question) {
			continue
		}

		const cachedAnswer = options.skipCacheRead ? null : await getCachedAnswer(question, promptVersion)
		if (cachedAnswer) {
			answers.push({ question, answer: cachedAnswer })
			history.push({ role: 'user', parts: [{ text: question }] })
			history.push({ role: 'model', parts: [{ text: cachedAnswer }] })
			continue
		}

		history.push({ role: 'user', parts: [{ text: question }] })

		const body: {
			contents: GeminiContent[]
			systemInstruction?: { parts: GeminiPart[] }
			generationConfig?: { responseMimeType?: string; responseSchema?: Record<string, unknown>; temperature?: number }
		} = {
			contents: history
		}

		if (options.systemInstruction?.trim()) {
			body.systemInstruction = {
				parts: [{ text: options.systemInstruction.trim() }]
			}
		}
		if (options.responseSchema) {
			body.generationConfig = { responseMimeType: 'application/json', responseSchema: options.responseSchema }
		}
		if (options.temperature !== undefined) {
			body.generationConfig = { ...body.generationConfig, temperature: options.temperature }
		}

		const response = await enqueueGeminiRequest(async () => {
			let attempt = 0

			while (true) {
				attempt += 1
				// Requests queued before the credits ran out don't go out either.
				if (creditsExhausted) {
					throw creditsExhaustedError()
				}

				if (cooldownUntil > Date.now()) {
					await sleep(cooldownUntil - Date.now())
				}

				await waitForRequestDelay(requestDelayMs)

				try {
					const res = await fetchWithTimeout(
						endpoint,
						{
							method: 'POST',
							headers: { 'Content-Type': 'application/json' },
							body: JSON.stringify(body)
						},
						requestTimeoutMs
					)

					if (res.status === 429) {
						const errorText = await res.text()
						if (isCreditsExhaustedResponse(res.status, errorText)) {
							throw creditsExhaustedError(errorText)
						}
						if (pauseForRateLimit(errorText, retryDelayMs)) {
							// Waiting out a quota pause doesn't use up a retry.
							attempt -= 1
							continue
						}

						if (attempt <= maxRetries + 1) {
							continue
						}

						throw new Error(`Gemini request failed (429): ${errorText}`)
					}

					return res
				} catch (error) {
					if (attempt <= maxRetries + 1 && isRetriableNetworkError(error)) {
						await sleep(retryDelayMs * attempt)
						continue
					}
					throw error
				}
			}
		})

		if (!response.ok) {
			const errorText = await response.text()
			if (isCreditsExhaustedResponse(response.status, errorText)) {
				throw creditsExhaustedError(errorText)
			}
			throw new Error(`Gemini request failed (${response.status}): ${errorText}`)
		}

		const data = (await response.json()) as GeminiApiResponse
		const answer =
			data.candidates?.[0]?.content?.parts
				?.map((part) => part.text ?? '')
				.join('\n')
				.trim() ?? ''

		if (!answer) {
			throw new Error('Gemini returned an empty response.')
		}

		if (!IS_PRODUCTION && options.logExchange !== false) {
			console.log(`Gemini response for question "${question}": ${answer}`)
		}
		answers.push({ question, answer })
		await setCachedAnswer(question, answer, promptVersion)
		history.push({ role: 'model', parts: [{ text: answer }] })
	}

	return answers
}
