import { describe, expect, it } from 'vitest';
import { readBodyWithin } from './ScraperHttpCache.js';

describe('readBodyWithin', () => {
  it('reads a body that arrives, and gives up on one that stalls part way', async () => {
    const whole = await readBodyWithin(new Response('<html>job</html>'), 1_000);
    expect(new TextDecoder().decode(whole)).toBe('<html>job</html>');

    // One chunk, then nothing: the read must end at the deadline instead of holding its caller.
    const stalled = new ReadableStream<Uint8Array>({ start(controller) { controller.enqueue(new TextEncoder().encode('<html>')); } });
    await expect(readBodyWithin(new Response(stalled), 50)).rejects.toThrow(/did not arrive/);
  });
});
