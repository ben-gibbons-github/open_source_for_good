export class RateLimitedScrapeError extends Error {
  status: number;
  url: string;
  method: string;

  constructor(status: number, url: string, method: string) {
    super(`Rate limited (${status}) for ${method} ${url}`);
    this.name = 'RateLimitedScrapeError';
    this.status = status;
    this.url = url;
    this.method = method;
  }
}

export function isRateLimitedScrapeError(error: unknown): error is RateLimitedScrapeError {
  return error instanceof RateLimitedScrapeError;
}

export function hasRateLimitErrorMessage(value: string | undefined): boolean {
  return /Rate limited \(|RateLimitedScrapeError/i.test(value || '');
}

export function isRateLimitedStatus(status: number): boolean {
  return status === 429 || status === 403;
}

/** robots.txt doesn't let scrapers fetch this URL (see RobotsPolicy.ts); nothing was requested. */
export class RobotsDisallowedError extends Error {
  url: string;
  rule: string | null;

  constructor(url: string, rule: string | null) {
    super(`robots.txt disallows ${url}${rule ? ` (${rule})` : ''}`);
    this.name = 'RobotsDisallowedError';
    this.url = url;
    this.rule = rule;
  }
}

export function isRobotsDisallowedError(error: unknown): error is RobotsDisallowedError {
  return error instanceof RobotsDisallowedError;
}
