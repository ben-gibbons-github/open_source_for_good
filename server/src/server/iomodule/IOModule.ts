import { type Server, type Socket } from 'socket.io'

import { setSocketClientKey, sweepIdleBuckets } from '../rateLimit/RateLimit.js'
import { emitInitialSocketState } from './emitInitialState.js'
import { registerSocketHandlers } from './registerSocketHandlers.js'
import type { RegisterIOModuleOptions } from './types.js'

const SOCKET_BUCKET_IDLE_MS = 10 * 60 * 1000
const SOCKET_BUCKET_SWEEP_MS = 60 * 1000

/** The visitor behind a socket, as the HTTP API's limits key it: Fly's client address, else the forwarded or direct one. */
function socketClientKey(socket: Socket): string {
  const header = (name: string) => {
    const value = socket.handshake.headers[name]
    return (Array.isArray(value) ? value[0] : value)?.split(',')[0]?.trim()
  }
  return `socket:${header('fly-client-ip') || header('x-forwarded-for') || socket.handshake.address || socket.id}`
}

export function registerIOModule(options: RegisterIOModuleOptions): void {
  const {
    io,
    searchMain,
    top100Search,
    searchEmployers,
    searchCompanyJobs,
    getJobs,
    getScrapeLoadDebugStats,
    getDebugCoverageStats,
    getCachedTagCloud,
    searchDebugEnabled,
    auditEnabled,
    isProduction,
  } = options

  // Visitors' buckets outlive their sockets; one idle for ten minutes is forgotten (and its address with it).
  setInterval(() => sweepIdleBuckets('socket:', SOCKET_BUCKET_IDLE_MS), SOCKET_BUCKET_SWEEP_MS).unref()

  io.on('connection', (socket) => {
    console.log(`Socket connected: ${socket.id}`)
    setSocketClientKey(socket.id, socketClientKey(socket))

    const jobs = getJobs()
    const scrapeLoadDebugStats = getScrapeLoadDebugStats()

    emitInitialSocketState({
      socket,
      jobs,
      scrapeLoadDebugStats,
      getDebugCoverageStats,
      getCachedTagCloud,
      searchDebugEnabled,
      auditEnabled,
      top100Search,
      getJobs,
    })

    registerSocketHandlers({
      socket,
      searchMain,
      searchEmployers,
      searchCompanyJobs,
      getJobs,
      searchDebugEnabled,
      isProduction,
    })
  })
}
