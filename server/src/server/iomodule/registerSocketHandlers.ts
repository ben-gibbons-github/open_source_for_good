import type { Socket } from 'socket.io'

import type SearchMain from '../../searching/searchMain/SearchMain.js'
import type SearchEmployers from '../../searching/searchEmployers/SearchEmployers.js'
import type SearchCompanyJobs from '../../searching/searchEmployers/SearchCompanyJobs.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { registerRerollAiDebugHandler } from '../RerollAiDebug.js'
import { registerSearchSocketOn } from './ioOnSearch.js'
import { registerSearchSuggestionsSocketOn } from './ioOnSearchSuggestions.js'
import { registerLocationsSearchSocketOn } from './ioOnLocationsSearch.js'
import { registerEmployerSearchSocketOn } from './ioOnEmployerSearch.js'
import { registerCompanyJobsSearchSocketOn } from './ioOnCompanyJobsSearch.js'
import { registerJobGetSocketOn } from './ioOnJobGet.js'
import { registerJobScoreBreakdownSocketOn } from './ioOnJobScoreBreakdown.js'
import { registerEmployerScorecardSocketOn } from './ioOnEmployerScorecard.js'
import { registerEmployerSourcesSocketOn } from './ioOnEmployerSources.js'
import { registerDisconnectSocketOn } from './ioOnDisconnect.js'

interface RegisterSocketHandlersOptions {
  socket: Socket
  searchMain: SearchMain
  searchEmployers: SearchEmployers
  searchCompanyJobs: SearchCompanyJobs
  getJobs: () => ScrapedJob[]
  searchDebugEnabled: boolean
  isProduction: boolean
}

export function registerSocketHandlers(options: RegisterSocketHandlersOptions): void {
  const {
    socket,
    searchMain,
    searchEmployers,
    searchCompanyJobs,
    getJobs,
    searchDebugEnabled,
    isProduction,
  } = options

  registerSearchSocketOn({
    socket,
    searchMain,
    getJobs,
    searchDebugEnabled,
    isProduction,
  })

  // Companies tab — new, isolated pathways; they don't touch registerSearchSocketOn/SearchMain above.
  registerEmployerSearchSocketOn({ socket, searchEmployers, getJobs })
  registerCompanyJobsSearchSocketOn({ socket, searchCompanyJobs, getJobs })

  // Direct links (#/...?job=<source_url>) — fetch that one job without running a search.
  registerJobGetSocketOn({ socket, getJobs })
  // The job tray's score breakdowns, asked for when a score is clicked (2026-10-17).
  registerJobScoreBreakdownSocketOn({ socket, getJobs })
  registerEmployerScorecardSocketOn({ socket })
  registerEmployerSourcesSocketOn({ socket })

  registerSearchSuggestionsSocketOn({ socket })
  registerLocationsSearchSocketOn({ socket })
  registerDisconnectSocketOn({ socket })

  registerRerollAiDebugHandler(socket, {
    searchDebugEnabled,
    getJobs,
  })
}
