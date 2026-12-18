// Who our crawler says it is. scraperFetch sends this User-Agent on every scraper request (a scraper
// can't swap in a browser's), robots.txt is read for the same name, and the URL explains the crawler
// and how to reach us. We never present ourselves as a browser: see ScrapingPolicy.md.

// The portal's own address. The default is a reserved .example name (RFC 2606): it points at nobody, so a crawl can never be mistaken for another
// site's. Set OPEN_SOURCE_SITE_URL to the real address BEFORE any scrape: VolunteerSites refuses to run while it is the placeholder.
export const SITE_BASE_URL = (process.env.OPEN_SOURCE_SITE_URL || 'https://opensourceforgood.example').replace(/\/$/, '');
export const SITE_URL_IS_PLACEHOLDER = /\.example$/i.test(new URL(SITE_BASE_URL).hostname);
export const BOT_INFO_URL = `${SITE_BASE_URL}/sources`;
export const ROBOTS_PRODUCT_TOKEN = 'OpenSourceForGoodBot';
/** Names robots.txt groups may still address us by (the crawler's earlier name). */
export const LEGACY_ROBOTS_TOKENS: string[] = [];
export const SCRAPER_USER_AGENT = `${ROBOTS_PRODUCT_TOKEN}/1.0 (+${BOT_INFO_URL})`;
/** The site's own requests that aren't scraping (geocoding, place search). */
export const SITE_USER_AGENT = `OpenSourceForGood/1.0 (+${SITE_BASE_URL}/contact)`;
export const SITE_REFERER = `${SITE_BASE_URL}/`;

/** A browser's User-Agent (or one dressed up as one); scraperFetch never sends these. */
export function looksLikeBrowserUserAgent(value: string): boolean {
  return /Mozilla\/|Chrome\/|Safari\/|AppleWebKit|Gecko\/|Firefox\/|Edg\/|Opera\//i.test(value);
}
