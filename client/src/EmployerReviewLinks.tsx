import Icon from './Icon'
import './EmployerReviewLinks.css'

/** Searches on the review sites everyone knows, for an employer whose research found no page of its own there. */
const REVIEW_SEARCHES: Array<[string, (name: string) => string]> = [
  ['Indeed', (name) => `https://www.indeed.com/companies/search?q=${encodeURIComponent(name)}`],
  ['Glassdoor', (name) => `https://www.glassdoor.com/Search/results.htm?keyword=${encodeURIComponent(name)}`],
]

/**
 * "Read more about this employer on Indeed · Glassdoor" (the owner's asks: the job window, 2026-10-05; the employer page's
 * hero, 2026-10-06): the employer's own review pages its research found, then a search on Indeed and Glassdoor for each
 * one not found.
 */
export default function EmployerReviewLinks({ companyName, found, className = '', compact = false }: { companyName?: string; found?: Array<{ site: string; url: string }>; className?: string; /** Inside the job window's header line: "Reviews:" and the sites. */ compact?: boolean }) {
  const name = String(companyName ?? '').trim()
  if (!name) return null
  const links = [...(found ?? []).map((link) => ({ ...link, search: false })),
    ...REVIEW_SEARCHES.filter(([site]) => !(found ?? []).some((link) => link.site === site)).map(([site, url]) => ({ site, url: url(name), search: true }))]
  return (
    <p className={`jd-review-links ${compact ? 'jd-review-links--compact' : ''} ${className}`.trim()}>
      {!compact && <Icon name="reviews" />}
      <span>{compact ? 'Reviews:' : 'Read more about this employer on'}</span>
      {links.map((link, i) => (
        <span key={link.site}>
          {i > 0 && <span className="jd-review-links__sep" aria-hidden="true">·</span>}
          <a href={link.url} target="_blank" rel="noopener noreferrer" title={link.search ? `Search ${link.site} for ${name}` : `${name} on ${link.site}`}>
            {link.site}
          </a>
        </span>
      ))}
    </p>
  )
}
