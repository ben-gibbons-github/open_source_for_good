import { useState } from 'react'
import './AdzunaCredit.css'

// Adzuna's API terms (server/terms/adzuna-api-terms.txt): each advert shown is labelled "Jobs by Adzuna", at least
// 116 x 23 pixels, with "Jobs" linked to Adzuna's site for the job's country and "Adzuna" being the Adzuna logo image,
// linked the same way. The logo is Adzuna's own (from adzuna.co.uk/press.html), kept at public/sources/adzuna-logo.png;
// until that file is there, the word stands in for it.
export const ADZUNA_LOGO = '/sources/adzuna-logo.png'

function adzunaHome(sourceUrl?: string): string {
  try {
    const host = new URL(String(sourceUrl ?? '')).hostname.toLowerCase()
    if (/(^|\.)adzuna\.[a-z.]+$/.test(host)) return `https://${host}/`
  } catch {
    // Not a URL: the UK site.
  }
  return 'https://www.adzuna.co.uk/'
}

export default function AdzunaCredit({ sourceUrl }: { sourceUrl?: string }) {
  const [logoMissing, setLogoMissing] = useState(false)
  const home = adzunaHome(sourceUrl)
  const stop = (event: React.MouseEvent) => event.stopPropagation()
  return (
    <span className="adzuna-credit">
      <a href={home} target="_blank" rel="noopener" onClick={stop}>Issues</a>
      <span aria-hidden="true">&nbsp;by&nbsp;</span>
      <a href={home} target="_blank" rel="noopener" onClick={stop} className="adzuna-credit__logo-link" aria-label="Adzuna">
        {logoMissing
          ? 'Adzuna'
          : <img src={ADZUNA_LOGO} alt="Adzuna" className="adzuna-credit__logo" onError={() => setLogoMissing(true)} />}
      </a>
    </span>
  )
}
