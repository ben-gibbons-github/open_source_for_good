import { type Server } from 'socket.io'

import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import type { ScrapeLoadDebugStats } from '../../scraping/core/ScrapeDebugTelemetry.js'
import SearchMain from '../../searching/searchMain/SearchMain.js'
import { Top100Search } from '../../searching/Top100Search.js'
import type SearchEmployers from '../../searching/searchEmployers/SearchEmployers.js'
import type SearchCompanyJobs from '../../searching/searchEmployers/SearchCompanyJobs.js'
import type { TagCloudEntry } from '../TagCloud.js'
import type { ServerDebugCoverageStats } from '../../utils/debugStats/DebugStats.js'

export interface RegisterIOModuleOptions {
  io: Server
  searchMain: SearchMain
  top100Search: Top100Search
  /** Companies tab — deliberately separate pathways from job search (see searching/searchEmployers/). */
  searchEmployers: SearchEmployers
  searchCompanyJobs: SearchCompanyJobs
  getJobs: () => ScrapedJob[]
  getScrapeLoadDebugStats: () => ScrapeLoadDebugStats | null
  getDebugCoverageStats: () => ServerDebugCoverageStats | null
  getCachedTagCloud: () => TagCloudEntry[]
  searchDebugEnabled: boolean
  auditEnabled: boolean
  isProduction: boolean
}
