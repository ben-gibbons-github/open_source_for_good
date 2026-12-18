import type { Socket } from 'socket.io';

import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import SearchEmployers, { type EmployerSearchPayload, type RankedEmployerWrapper } from '../../searching/searchEmployers/SearchEmployers.js';
import {
  callbackRateLimitError,
  consumeLeakyBucket,
  emitRateLimitError,
} from '../rateLimit/RateLimit.js';
import { clearActiveOperation, setActiveOperation } from '../ServerActivityTracker.js';
import { withBoundedPage } from './socketPage.js';

interface RegisterEmployerSearchSocketOnOptions {
  socket: Socket;
  searchEmployers: SearchEmployers;
  getJobs: () => ScrapedJob[];
}

/** Registers the "Companies" tab's search pathway — deliberately separate from the job-search socket handler. */
export function registerEmployerSearchSocketOn(options: RegisterEmployerSearchSocketOnOptions): void {
  const { socket, searchEmployers, getJobs } = options;

  socket.on(
    'employers:search',
    async (
      payload: EmployerSearchPayload,
      callback?: (response: { results: RankedEmployerWrapper[]; total: number; error?: string }) => void,
    ) => {
      if (!consumeLeakyBucket(socket.id, 'employers:search')) {
        emitRateLimitError(socket, 'employers:search');
        callbackRateLimitError(callback, {
          results: [],
          total: 0,
          error: 'Rate limit exceeded for employer search',
        });
        return;
      }

      try {
        const label = `employers:search query="${String(payload?.query ?? '').slice(0, 40)}"`;
        setActiveOperation(label);
        const results = await searchEmployers.search(getJobs(), withBoundedPage(payload));
        clearActiveOperation(label);
        const response = { results: results.matched, total: results.size };
        callback?.(response);
        socket.emit('employers:results', response);
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        console.error(`Employer search failed: ${message}`);
        const errorResponse = { results: [], total: 0, error: 'Employer search failed' };
        callback?.(errorResponse);
        socket.emit('employers:results', errorResponse);
      }
    },
  );
}
