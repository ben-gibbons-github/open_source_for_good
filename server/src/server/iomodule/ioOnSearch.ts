import type { Socket } from 'socket.io';

import SearchMain, { type SearchPayload, type RankedJobWrapper, type SearchResultMeta } from '../../searching/searchMain/SearchMain.js';
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import {
  callbackRateLimitError,
  consumeLeakyBucket,
  emitRateLimitError,
} from '../rateLimit/RateLimit.js';
import { clearActiveOperation, setActiveOperation } from '../ServerActivityTracker.js';
import { forClient, withBoundedPage } from './socketPage.js';

interface RegisterSearchSocketOnOptions {
  socket: Socket;
  searchMain: SearchMain;
  getJobs: () => ScrapedJob[];
  searchDebugEnabled: boolean;
  isProduction: boolean;
}

export function registerSearchSocketOn(options: RegisterSearchSocketOnOptions): void {
  const {
    socket,
    searchMain,
    getJobs,
    searchDebugEnabled,
    isProduction,
  } = options;

  socket.on(
    'search',
    async (
      payload: SearchPayload,
      // The acknowledgement says only how it went: the results come once, as 'search:results' (they came twice, 2.4 MB each).
      callback?: (response: { total: number; resultCount: number; error?: string }) => void,
    ) => {
      if (!consumeLeakyBucket(socket.id, 'search')) {
        emitRateLimitError(socket, 'search');
        callbackRateLimitError(callback, {
          total: 0,
          resultCount: 0,
          error: 'Rate limit exceeded for search',
        });
        return;
      }

      try {
        const searchLabel = `search query="${String(payload?.query ?? '').slice(0, 40)}"`;
        setActiveOperation(searchLabel);
        const results = await searchMain.search(getJobs(), withBoundedPage(payload), searchDebugEnabled);
        clearActiveOperation(searchLabel);
        const response = forClient({
          results: results.matched as RankedJobWrapper[],
          total: results.size,
          meta: results.meta as SearchResultMeta | undefined,
        });

        if (!isProduction) {
          console.log('payload?.command', payload?.command);
        }

        callback?.({ total: response.total, resultCount: response.results.length });
        if (isProduction) {
          console.log(`Search completed. results found: ${results.size}`);
        }
        socket.emit('search:results', response);
        await new Promise<void>((resolve) => setImmediate(resolve));
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        console.error(`Search failed: ${message}`);
        const errorResponse = {
          results: [],
          total: 0,
          meta: undefined,
          error: 'Search failed',
        };
        callback?.({ total: 0, resultCount: 0, error: errorResponse.error });
        socket.emit('search:results', errorResponse);
      }
    },
  );
}
