export type RateLimitEventName =
  | 'client:hello'
  | 'search'
  | 'search:auditAll'
  | 'search:suggestions'
  | 'locations:search'
  | 'job:audit'
  | 'employers:search'
  | 'company:jobs'
  | 'job:get'
  | 'employer:scorecard'
  | 'employer:sources'

export interface LeakyBucketConfig {
  capacity: number
  leakPerSecond: number
}

export interface LeakyBucketState {
  level: number
  lastUpdatedAtMs: number
}
