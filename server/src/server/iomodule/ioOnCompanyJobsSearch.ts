import type { Socket } from 'socket.io';

import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import type { RankedJobWrapper } from '../../searching/SearchInterfaces.js';
import SearchCompanyJobs, { type CompanyJobsPayload } from '../../searching/searchEmployers/SearchCompanyJobs.js';
import type { RankedEmployerWrapper } from '../../searching/searchEmployers/EmployerSearchInterfaces.js';
import {
  callbackRateLimitError,
  consumeLeakyBucket,
  emitRateLimitError,
} from '../rateLimit/RateLimit.js';
import { clearActiveOperation, setActiveOperation } from '../ServerActivityTracker.js';
import { withBoundedPage } from './socketPage.js';

interface RegisterCompanyJobsSearchSocketOnOptions {
  socket: Socket;
  searchCompanyJobs: SearchCompanyJobs;
  getJobs: () => ScrapedJob[];
}

/**
 * Registers the "one employer's jobs" pathway opened by clicking an employer in the Companies tab.
 * Deliberately separate from the regular job-search socket handler (`search`) — this one filters to
 * a single company instead of running the free-text query/eligibility pipeline.
 */
export function registerCompanyJobsSearchSocketOn(options: RegisterCompanyJobsSearchSocketOnOptions): void {
  const { socket, searchCompanyJobs, getJobs } = options;

  socket.on(
    'company:jobs',
    async (
      payload: CompanyJobsPayload,
      callback?: (response: { results: RankedJobWrapper[]; total: number; totalBeforeQuery: number; companyName: string; employer: RankedEmployerWrapper | null; error?: string }) => void,
    ) => {
      if (!consumeLeakyBucket(socket.id, 'company:jobs')) {
        emitRateLimitError(socket, 'company:jobs');
        callbackRateLimitError(callback, {
          results: [],
          total: 0,
          totalBeforeQuery: 0,
          companyName: '',
          employer: null,
          error: 'Rate limit exceeded for company job search',
        });
        return;
      }

      try {
        const label = `company:jobs company="${String(payload?.companyName ?? '').slice(0, 60)}"`;
        setActiveOperation(label);
        const results = await searchCompanyJobs.search(getJobs(), withBoundedPage(payload));
        clearActiveOperation(label);
        const response = { results: results.matched, total: results.size, totalBeforeQuery: results.totalBeforeQuery, companyName: results.companyName, employer: results.employer };
        callback?.(response);
        socket.emit('company:jobsResults', response);
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        console.error(`Company jobs search failed: ${message}`);
        const errorResponse = { results: [], total: 0, totalBeforeQuery: 0, companyName: '', employer: null, error: 'Company jobs search failed' };
        callback?.(errorResponse);
        socket.emit('company:jobsResults', errorResponse);
      }
    },
  );
}
