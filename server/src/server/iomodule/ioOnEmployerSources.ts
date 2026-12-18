import type { Socket } from 'socket.io';

import { citedSourcesByNumber, type CitationSource } from '../../searching/scorecard/EmployerScorecardStore.js';
import { callbackRateLimitError, consumeLeakyBucket, emitRateLimitError } from '../rateLimit/RateLimit.js';

// The sources an employer's summaries cite, for a citation popover or a summary's sources list as it opens (2026-10-17):
// results pages send only their numbers (socketPage.ts forClient). The same employer and numbers give what the page used
// to carry inline (EmployerScorecardStore.citedSourcesByNumber).

const MAX_NUMBERS = 1_000;
const MAX_NAME = 500;

export interface EmployerSourcesRequest {
  employerName?: unknown;
  numbers?: unknown;
}

export interface EmployerSourcesResponse {
  sources: CitationSource[];
  error?: string;
}

/** The request's employer and source numbers, or null when it isn't one this answers. */
export function readSourcesRequest(payload: EmployerSourcesRequest | undefined): { employerName: string; numbers: Set<number> } | null {
  const employerName = typeof payload?.employerName === 'string' ? payload.employerName.trim() : '';
  const numbers = Array.isArray(payload?.numbers) ? payload.numbers : null;
  if (!employerName || employerName.length > MAX_NAME || !numbers || numbers.length === 0 || numbers.length > MAX_NUMBERS) return null;
  if (!numbers.every((n) => Number.isInteger(n))) return null;
  return { employerName, numbers: new Set(numbers as number[]) };
}

export function registerEmployerSourcesSocketOn(options: { socket: Socket }): void {
  const { socket } = options;
  socket.on('employer:sources', (payload: EmployerSourcesRequest, callback?: (response: EmployerSourcesResponse) => void) => {
    if (typeof callback !== 'function') return;
    if (!consumeLeakyBucket(socket.id, 'employer:sources')) {
      emitRateLimitError(socket, 'employer:sources');
      callbackRateLimitError(callback, { sources: [], error: 'Rate limit exceeded for cited sources' });
      return;
    }
    try {
      const request = readSourcesRequest(payload);
      if (!request) {
        callback({ sources: [], error: 'Name an employer and the numbers of its sources' });
        return;
      }
      callback({ sources: citedSourcesByNumber(request.employerName, request.numbers) ?? [] });
    } catch (error) {
      console.warn('[EmployerSources] Lookup failed:', error);
      callback({ sources: [], error: 'The sources are unavailable' });
    }
  });
}
