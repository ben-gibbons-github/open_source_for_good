import { describe, expect, it } from 'vitest'
import { citedNumbers, distinctiveWords, judgeReading, linkDue, RECHECK_AFTER_MS, researchSnippets } from './SummaryLinkCheck.js'

const RESEARCH = {
  title: 'Acme to pay $2 million to settle overtime class action',
  snippet: 'Acme Corporation agreed to pay two million dollars to settle a class action brought by warehouse workers who said the ' +
    'company failed to pay overtime for pre-shift security screenings at its distribution centers in Ohio and Kentucky, court records show.',
}
const ARTICLE = `<html><head><title>${RESEARCH.title} | Local News</title></head><body><nav>Menu</nav><article><h1>${RESEARCH.title}</h1>` +
  `<p>${RESEARCH.snippet}</p>${'<p>The settlement still needs a judge\'s approval, lawyers for the workers said on Tuesday. '.repeat(20)}</p></article></body></html>`

describe('link rot in the AI summaries (the owner\'s ask, 2026-10-04)', () => {
  it('reads which sources a summary cites, and what research read at each', () => {
    expect(citedNumbers('Reviewers praise pay [3]. A suit [12, 4] and a fine [12].')).toEqual([3, 4, 12])
    const prompt = '## Research evidence\n### Lawsuits\n[12] news.com, 2026-05-01: Acme settles — Acme agreed to pay. <https://news.com/a>\n'
    expect(researchSnippets(prompt).get(12)).toEqual({ title: 'Acme settles', snippet: 'Acme agreed to pay.' })
  })

  it('counts a page gone, a "not found" page or a redirect to the front page as a dead link', () => {
    const url = 'https://news.com/2026/acme-settles-overtime'
    expect(judgeReading(url, { outcome: 'gone', finalUrl: url, html: '' }, RESEARCH).outcome).toBe('broken')
    expect(judgeReading(url, { outcome: 'ok', finalUrl: 'https://news.com/', html: ARTICLE }, RESEARCH).outcome).toBe('broken')
    const notFound = '<html><head><title>Page not found | Local News</title></head><body>Sorry.</body></html>'
    expect(judgeReading(url, { outcome: 'ok', finalUrl: url, html: notFound }, RESEARCH).outcome).toBe('broken')
  })

  it('counts a full page that no longer holds the research snippet or its title as changed', () => {
    const url = 'https://news.com/2026/acme-settles-overtime'
    const other = `<html><head><title>Weekend weather: storms ahead</title></head><body><h1>Weekend weather</h1>${'<p>Forecasters expect heavy rain and wind across the region through Sunday evening, with flooding possible near rivers.</p>'.repeat(20)}</body></html>`
    expect(judgeReading(url, { outcome: 'ok', finalUrl: url, html: other }, RESEARCH).outcome).toBe('changed')
    expect(judgeReading(url, { outcome: 'ok', finalUrl: url, html: ARTICLE }, RESEARCH).outcome).toBe('ok')
  })

  it("leaves a link unverified when the site refuses or can't say, and never judges a short or non-HTML page", () => {
    const url = 'https://news.com/2026/acme-settles-overtime'
    expect(judgeReading(url, { outcome: 'robots', finalUrl: url, html: '' }, RESEARCH).outcome).toBe('unverified')
    expect(judgeReading(url, { outcome: 'unreadable', finalUrl: url, html: '', detail: '403' }, RESEARCH).outcome).toBe('unverified')
    expect(judgeReading(url, { outcome: 'error', finalUrl: url, html: '', detail: '503' }, RESEARCH).outcome).toBe('unverified')
    expect(judgeReading(url, { outcome: 'error', finalUrl: url, html: '', retryAfterMs: 60_000 }, RESEARCH).outcome).toBe('unverified')
    expect(judgeReading(url, { outcome: 'error', finalUrl: url, html: '', detail: 'fetch failed' }, RESEARCH).outcome).toBe('error')
    expect(judgeReading(url, { outcome: 'ok', finalUrl: url, html: '<html><title>App</title><div id="root"></div></html>' }, RESEARCH).outcome).toBe('ok')
    expect(judgeReading('https://sec.gov/a.pdf', { outcome: 'ok', finalUrl: 'https://sec.gov/a.pdf', html: '' }, RESEARCH).outcome).toBe('ok')
    // An article about a "Section 404" permit isn't a not-found page.
    const permit = ARTICLE.replace('| Local News', '| Section 404 permit')
    expect(judgeReading(url, { outcome: 'ok', finalUrl: url, html: permit }, RESEARCH).outcome).toBe('ok')
  })

  it('reads a link again 45 days after its last reading, and a failed one a day later', () => {
    const now = Date.now()
    expect(linkDue(undefined, now)).toBe(true)
    expect(linkDue({ url: 'u', checkedAtMs: now - RECHECK_AFTER_MS + 1000, outcome: 'ok', failures: 0, detail: '' }, now)).toBe(false)
    expect(linkDue({ url: 'u', checkedAtMs: now - RECHECK_AFTER_MS, outcome: 'ok', failures: 0, detail: '' }, now)).toBe(true)
    expect(linkDue({ url: 'u', checkedAtMs: now - 25 * 3_600_000, outcome: 'error', failures: 1, detail: '' }, now)).toBe(true)
    expect(distinctiveWords('The 2,300 reviews of Acme Corp')).toEqual(new Set(['reviews', 'acme', 'corp']))
  })
})
