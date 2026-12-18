/**
 * Dev client only: a big red X over a job or employer the live site drops for serious red flags (the server's
 * RedFlagHiding.ts sends the reasons only when it runs in dev mode). Clicks pass through to the tile underneath.
 */
export default function LiveHiddenX({ reasons }: { reasons?: string[] }) {
  if (!import.meta.env.DEV || !reasons || reasons.length === 0) return null
  return (
    <div className="live-hidden-x" aria-hidden="true" title={`Dropped on the live site: ${reasons.join('; ')}`}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none">
        <line x1="3" y1="3" x2="97" y2="97" />
        <line x1="97" y1="3" x2="3" y2="97" />
      </svg>
    </div>
  )
}
