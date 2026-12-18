import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchTermsDocument, htmlToTermsText } from './TermsDocuments.js';
import { classifyTermsText } from '../pageSignals/EmployerTerms.js';

const fetched = vi.hoisted(() => ({ response: null as Response | null }));
vi.mock('../httpCache/ScraperHttpCache.js', () => ({ scraperFetch: async () => fetched.response }));

const clause = 'You are not allowed to modify, copy, distribute, transmit, display, perform, reproduce, publish, license, create derivative works from, transfer or sell any information obtained directly from the Services. ';

describe('terms pages as text', () => {
  it('reads the <main> element when it holds the terms', () => {
    const html = `<html><body><nav>Menu Home Shop</nav><main><h1>Terms</h1><p>${clause.repeat(4)}</p></main><footer>© Acme</footer></body></html>`;
    const text = htmlToTermsText(html);
    expect(text).toContain('You are not allowed to modify');
    expect(text).not.toContain('Menu Home Shop');
  });

  it("reads the whole body when <main> is (nearly) empty, as on 7-Eleven's terms page (2026-10-10)", () => {
    const html = `<html><head><title>Terms</title></head><body><main class="page"></main><div class="legal"><h1>Terms</h1><p>${clause.repeat(4)}</p></div></body></html>`;
    const text = htmlToTermsText(html);
    expect(text).toContain('You are not allowed to modify');
    expect(classifyTermsText(text)?.category).toBe('reproduction');
  });
});

describe('terms documents', () => {
  afterEach(() => vi.useRealTimers());

  it('gives up on a body that stalls part way, instead of waiting for it (2026-10-10: the re-read sat 20 minutes on one page)', async () => {
    vi.useFakeTimers();
    const body = new ReadableStream<Uint8Array>({
      start(controller) { controller.enqueue(new TextEncoder().encode('<html><body><main>Impressum')); },
    });
    fetched.response = new Response(body, { status: 200, headers: { 'content-type': 'text/html' } });
    const reading = fetchTermsDocument('https://example.com/impressum', 'html');
    const outcome = expect(reading).rejects.toThrow(/did not arrive within 60 s/);
    await vi.advanceTimersByTimeAsync(60_000);
    await outcome;
  });

  it('reads a whole body that arrives', async () => {
    fetched.response = new Response(`<html><body><main><h1>Terms</h1><p>${clause.repeat(4)}</p></main></body></html>`, { status: 200 });
    const document = await fetchTermsDocument('https://example.com/terms', 'html');
    expect(document.text).toContain('You are not allowed to modify');
  });
});
