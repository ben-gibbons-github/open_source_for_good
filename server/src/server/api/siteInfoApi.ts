import type { Express } from 'express'
import {
  BLOCKED_SOURCES,
  getHiddenComponents,
  getOperatorContact,
  HOST_PACING_RULES,
  PAUSED_SOURCES,
  SOURCE_POLICY_CHECKED_ON,
} from '../../scraping/core/SourceCompliance.js'
import { ROBOTS_PRODUCT_TOKEN, SCRAPER_USER_AGENT } from '../../scraping/core/httpCache/ScraperIdentity.js'
import { exchangeRates } from '../../salary/ExchangeRates.js'
import { loadScorecardConfig } from '../../searching/scorecard/CompanyScorecard.js'

/** The scorecard version the site scores with (the methodology page describes it), or null when it can't be read. */
function scorecardVersion(): string | null {
  try {
    return loadScorecardConfig().scorecardVersion
  } catch {
    return null
  }
}

// What the Sources and Contact pages show: who runs the site, how our crawler behaves, and the sources
// we don't use and why (SourceCompliance.ts is the one list both the scrapers and these pages read).
export function registerSiteInfoApi(app: Express): void {
  // Rates for showing pay in the visitor's currency (salary/ExchangeRates.ts): the ECB's, kept half a day.
  app.get('/api/exchange-rates', async (_req, res) => {
    res.set('Cache-Control', 'public, max-age=3600')
    res.json(await exchangeRates())
  })

  app.get('/api/site-info', (_req, res) => {
    res.json({
      operator: getOperatorContact(),
      hiddenSources: [...getHiddenComponents()],
      crawler: {
        userAgent: SCRAPER_USER_AGENT,
        robotsToken: ROBOTS_PRODUCT_TOKEN,
        pacing: HOST_PACING_RULES.map(({ domain, minIntervalMs, why }) => ({ domain, minIntervalMs, why })),
      },
      policyCheckedOn: SOURCE_POLICY_CHECKED_ON,
      blockedSources: Object.entries(BLOCKED_SOURCES).map(([component, source]) => ({ component, ...source })),
      pausedSources: Object.entries(PAUSED_SOURCES).map(([component, source]) => ({ component, ...source })),
      scorecardVersion: scorecardVersion(),
    })
  })
}
