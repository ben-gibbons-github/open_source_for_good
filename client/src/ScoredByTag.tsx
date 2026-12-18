/**
 * Dev client only: who wrote the employer's scorecard answer and when (the owner, 2026-10-10: "it should show in the dev
 * build on each employer who scored it & when"). The server sends `scoredBy` only when it isn't the live site.
 */
import { scorerLabel } from './scorerLabel'
export default function ScoredByTag({ scoredBy }: { scoredBy?: { by: string; at?: string } }) {
  if (!import.meta.env.DEV || !scoredBy) return null
  const label = `Scored by ${scorerLabel(scoredBy.by)}${scoredBy.at ? ` · ${scoredBy.at}` : ''}`
  return <div className="scored-by-tag" title={label}>{label}</div>
}
