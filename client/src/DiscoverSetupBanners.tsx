import { useState } from 'react'
import Icon from './Icon'
import './DiscoverSetupBanners.css'

const DISMISSED_KEY = 'jobFinder_dismissedSetupBanners_v1'

type BannerKey = 'resume'

function loadDismissed(): Record<BannerKey, boolean> {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(DISMISSED_KEY) ?? '{}') as Partial<Record<BannerKey, boolean>>
    return { resume: Boolean(parsed.resume) }
  } catch {
    return { resume: false }
  }
}

function saveDismissed(next: Record<BannerKey, boolean>): void {
  try {
    window.localStorage.setItem(DISMISSED_KEY, JSON.stringify(next))
  } catch {
    // Storage can be unavailable (private mode); the banner just won't stay dismissed.
  }
}

interface DiscoverSetupBannersProps {
  hasResume: boolean
  totalJobsInDb: number
  onOpenResume: () => void
  onDismissedChange?: (dismissed: Record<BannerKey, boolean>) => void
}

/** Prompts shown above the Discover results when the search isn't using a resume yet. */
export default function DiscoverSetupBanners({
  hasResume,
  totalJobsInDb,
  onOpenResume,
  onDismissedChange,
}: DiscoverSetupBannersProps) {
  const [dismissed, setDismissed] = useState(loadDismissed)

  const dismiss = (key: BannerKey) => {
    setDismissed((prev) => {
      const next = { ...prev, [key]: true }
      saveDismissed(next)
      onDismissedChange?.(next)
      return next
    })
  }

  const showResumeBanner = !hasResume && !dismissed.resume

  if (!showResumeBanner) {
    return null
  }

  const roleCount = totalJobsInDb > 0 ? `${totalJobsInDb.toLocaleString()}+` : 'thousands of'

  return (
    <div className="setup-banners">
      {showResumeBanner && (
        <div className="setup-banner setup-banner--resume">
          <button
            type="button"
            className="setup-banner__close"
            onClick={() => dismiss('resume')}
            aria-label="Dismiss resume prompt"
          >
            <Icon name="close" />
          </button>
          <span className="setup-banner__icon">
            <Icon name="description" />
          </span>
          <div className="setup-banner__body">
            <div className="setup-banner__title-row">
              <h2 className="setup-banner__title">Unlock Personalized Matches</h2>
              <span className="setup-banner__pill">Resume based matching</span>
            </div>
            <p className="setup-banner__desc">
              Upload your resume to activate Resume matching across {roleCount} roles.
            </p>
            <p className="setup-banner__fine">
              <Icon name="lock" />
              Parsed in your browser · sent with each search only to score matches
            </p>
          </div>
          <div className="setup-banner__actions">
            <button type="button" className="setup-banner__dismiss" onClick={() => dismiss('resume')}>
              Dismiss
            </button>
            <button type="button" className="setup-banner__cta" onClick={onOpenResume}>
              <Icon name="upload" />
              Upload Resume
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
