import { describe, expect, it } from 'vitest';

import { getCachedAnswer, setCachedAnswer, warmLlmAnswerCache } from './LLMCache.js';

describe('LLM answer cache backed by SQLite', () => {
  it('reads answers by question and prompt version straight from the database', async () => {
    const question = `Is this a test question? ${Math.random()}`;
    const before = await warmLlmAnswerCache();
    await setCachedAnswer(question, 'answer for v1', '1.0');
    await setCachedAnswer(question, 'answer for v2', '2.0');
    expect(await getCachedAnswer(question, '1.0')).toBe('answer for v1');
    expect(await getCachedAnswer(`  ${question}  `, '2.0')).toBe('answer for v2');
    expect(await getCachedAnswer(question, '3.0')).toBeNull();
    expect(await warmLlmAnswerCache()).toBe(before + 2);
  });
});
