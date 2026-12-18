import type { Socket } from 'socket.io';

import { getJobTitleSuggestion, getSearchSuggestionOptions } from '../../searching/searchSuggestions/SearchSuggestion.js';
import { buildResumeSuggestions } from '../../searching/searchSuggestions/ResumeSuggestions.js';
import {
  callbackRateLimitError,
  consumeLeakyBucket,
  emitRateLimitError,
} from '../rateLimit/RateLimit.js';
import { MAX_QUERY_CHARS } from '../../searching/searchMain/helpers.js';
import { getSearchIndex } from '../../searchIndex/searchIndexRuntime.js';
import { queryWords } from '../../searchIndex/searchText.js';
import { resumeTitleWords } from '../../searchIndex/titlePools.js';
import { normalizedResume, storeWords } from '../../searchIndex/resumeNormalize.js';
import { FILLER_TOKENS } from '../../searching/FillerTokens.js';

/** A résumé's text is long; the words that pick its titles are near the top (python/experiments/2026-10-06_resume_candidates.ipynb). */
const MAX_RESUME_CHARS = 60_000;

/**
 * Searches to start from, built from the visitor's résumé (the owner, 2026-10-16: "starting suggestions for the search
 * popover ... built off of the user's uploaded resume"): the job titles the résumé names, then the title words it fits best
 * (titlePools.resumeTitleWords, as a résumé-only search picks its jobs), then titles starting with them (ResumeSuggestions.ts).
 */
export function resumeSearchSuggestions(resumeText: string, limit = 8): Array<{ value: string; type: 'job' }> {
  const index = getSearchIndex();
  const text = (index ? normalizedResume(resumeText.slice(0, MAX_RESUME_CHARS), storeWords(index.store)) : resumeText).trim();
  if (!index || text === '') return [];
  const words = resumeTitleWords(index.store, new Set(queryWords(text, FILLER_TOKENS).flatMap((word) => word.forms)), 6);
  const completions = (word: string) => getSearchSuggestionOptions(word, 8).filter((entry) => entry.type === 'job').map((entry) => entry.value);
  return buildResumeSuggestions(text, words, getJobTitleSuggestion, completions, limit).map((value) => ({ value, type: 'job' as const }));
}

interface RegisterSearchSuggestionsSocketOnOptions {
  socket: Socket;
}

export function registerSearchSuggestionsSocketOn(options: RegisterSearchSuggestionsSocketOnOptions): void {
  const { socket } = options;

  socket.on(
    'search:resumeSuggestions',
    (
      payload: { resumeText?: string; limit?: number },
      callback?: (response: { suggestions: Array<{ value: string; type: 'job' }>; error?: string }) => void,
    ) => {
      if (!consumeLeakyBucket(socket.id, 'search:suggestions')) {
        emitRateLimitError(socket, 'search:suggestions');
        callbackRateLimitError(callback, { suggestions: [], error: 'Rate limit exceeded for search suggestions' });
        return;
      }
      try {
        const limit = Math.max(1, Math.min(12, Number(payload?.limit ?? 8)));
        callback?.({ suggestions: resumeSearchSuggestions(String(payload?.resumeText ?? ''), limit) });
      } catch (error) {
        console.error(`Resume search suggestions failed: ${error instanceof Error ? error.message : String(error)}`);
        callback?.({ suggestions: [], error: 'Failed to load suggestions' });
      }
    },
  );

  socket.on(
    'search:suggestions',
    (
      payload: { query?: string; limit?: number },
      callback?: (response: { suggestions: Array<{ value: string; type: 'company' | 'job' }>; error?: string }) => void,
    ) => {
      if (!consumeLeakyBucket(socket.id, 'search:suggestions')) {
        emitRateLimitError(socket, 'search:suggestions');
        callbackRateLimitError(callback, {
          suggestions: [],
          error: 'Rate limit exceeded for search suggestions',
        });
        return;
      }

      const query = String(payload?.query ?? '').trim().slice(0, MAX_QUERY_CHARS);
      const limit = Math.max(1, Math.min(15, Number(payload?.limit ?? 8)));

      if (query.length < 2) {
        callback?.({ suggestions: [] });
        return;
      }

      try {
        const suggestions = getSearchSuggestionOptions(query, limit);
        callback?.({ suggestions });
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        console.error(`Search suggestion failed for "${query}": ${message}`);
        callback?.({ suggestions: [], error: 'Failed to load suggestions' });
      }
    },
  );
}
