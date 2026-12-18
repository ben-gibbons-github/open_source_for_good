// The job tray's score breakdowns (JobTileStatsPopover.tsx). 2026-10-17 (the owner: "make total, resume and fresh
// clickable. If you click any of them, it opens a tray below the scores that show how that score was calculated
// with breakdowns"): the total from the search's parts (RankedJobWrapper.totalParts: each score times the weight the
// ranking gave it, over the weights' sum); the others from the server's job:scoreBreakdown (ioOnJobScoreBreakdown.ts),
// asked for on the first click.
import { ORG_HEALTH } from './scoreNames'

export interface TotalParts { parts: Array<{ key: string; score: number; weight: number; assumed?: boolean }>; bonus?: number }

const LABELS: Record<string, string> = {
  resume: 'Resume', impact: 'Impact', qualityOfLife: 'QoL', fresh: 'Fresh', audit: ORG_HEALTH,
}

const pct = (score: number) => `${Math.round(score * 100)}%`
const num = (value: number) => (Math.abs(value - Math.round(value)) < 0.005 ? String(Math.round(value)) : value.toFixed(2))

/** The total's breakdown: each score × its weight, summed, over the weights' sum. */
export function TotalBreakdown({ total, totalParts }: { total?: number; totalParts?: TotalParts }) {
  if (!totalParts || totalParts.parts.length === 0) {
    return <p>The average of the scores, each weighted by your score weights. Run the search again to see its parts.</p>
  }
  const counted = totalParts.parts.filter((part) => part.weight > 0)
  const weightSum = totalParts.parts.reduce((sum, part) => sum + part.weight, 0)
  const sum = totalParts.parts.reduce((total, part) => total + part.score * part.weight, 0) + (totalParts.bonus ?? 0)
  return (
    <>
      <p>Each score times its weight (your weight, with each employer score's share in the ranking), added up and divided by
        the weights' sum.</p>
      <table className="score-breakdown__table">
        <tbody>
          {counted.map((part) => (
            <tr key={part.key}>
              <th scope="row">{LABELS[part.key] ?? part.key}{part.assumed ? '*' : ''}</th>
              <td>{pct(part.score)}</td>
              <td>× {num(part.weight)}</td>
              <td>= {num(part.score * part.weight)}</td>
            </tr>
          ))}
          {totalParts.bonus ? (
            <tr><th scope="row">Added by you</th><td /><td /><td>+ {num(totalParts.bonus)}</td></tr>
          ) : null}
          <tr className="score-breakdown__sum">
            <th scope="row">Total</th>
            <td colSpan={3}>{num(sum)} ÷ {num(weightSum)} = {pct(typeof total === 'number' ? total : weightSum > 0 ? Math.min(1, sum / weightSum) : 0)}</td>
          </tr>
        </tbody>
      </table>
      {counted.some((part) => part.assumed) && <p className="score-breakdown__note">* No pay known for this job: counted at the median of this search's pay.</p>}
      {counted.length < totalParts.parts.length && <p className="score-breakdown__note">Scores with a weight of 0 aren't counted.</p>}
    </>
  )
}

/** The server's breakdown of one job's scores (server/src/server/iomodule/ioOnJobScoreBreakdown.ts). */
export interface JobScoreBreakdown {
  resume: {
    score: number
    hasResume: boolean
    /** The factor this search lifted its résumé scores by, so its best match tops the scale; and the score before it. */
    stretch?: number
    beforeStretch?: number
    explanation?: {
      score: number
      beforeCurve?: number
      curve?: { floor: number; full: number }
      titleCover: number
      textHits: number
      keywordPools: number | null
      mix: { cover: number; hits: number; pool: number }
      raw: number
      titleWords: Array<{ word: string; held: boolean; inHeadline: boolean }>
      matchedWords: Array<{ word: string; inTitle: boolean }>
      pools: Array<{ word: string; coverage: number }>
    }
  }
  fresh: { score: number; posted: string | null; daysAgo: number | null; stale: boolean }
}

export function ResumeBreakdown({ data }: { data: JobScoreBreakdown['resume'] }) {
  if (!data.hasResume) return <p>Upload a resume to score how well opportunities match it.</p>
  const x = data.explanation
  if (!x) return <p>Matched by the words your resume shares with the job's title and text: {pct(data.score)}{typeof data.stretch === 'number' ? ` (lifted ×${data.stretch.toFixed(2)} so your best match in this search reaches 100%)` : ''}.</p>
  const rows = [
    { label: "Job title words your resume holds", value: x.titleCover, share: x.mix.cover, note: 'rarer words count more; held in your opening line counts most' },
    { label: "Your resume's words found in the job", value: x.textHits, share: x.mix.hits, note: 'a word in the title counts three times' },
    ...(x.keywordPools !== null ? [{ label: 'Keywords that go with this job title', value: x.keywordPools, share: x.mix.pool, note: "how much of each title word's usual keywords your resume holds" }] : []),
  ]
  return (
    <>
      <table className="score-breakdown__table">
        <tbody>
          {rows.map((row) => (
            <tr key={row.label} title={row.note}>
              <th scope="row">{row.label}</th>
              <td>{pct(row.value)}</td>
              <td>× {num(row.share)}</td>
              <td>= {num(row.value * row.share)}</td>
            </tr>
          ))}
          <tr className="score-breakdown__sum">
            <th scope="row">Resume score</th>
            <td colSpan={3}>{num(x.raw)} → {typeof x.beforeCurve === 'number' ? `${pct(x.beforeCurve)} → ` : ''}{typeof data.beforeStretch === 'number' ? `${pct(data.beforeStretch)} → ` : ''}{pct(data.score)}</td>
          </tr>
        </tbody>
      </table>
      <p className="score-breakdown__note">The sum is stretched to the old matcher's scale: ×1.6 up to 0.5, then gently up to 100%.
        {x.curve ? ` Then weak fits are cut hard: under ${pct(x.curve.floor)} counts as 0%, from ${pct(x.curve.full)} as 100%, in proportion between.` : ''}
        {typeof data.stretch === 'number' ? ` Scores are relative to your search: they're lifted ×${data.stretch.toFixed(2)} so your best match reaches 100%.` : ''}</p>
      {x.titleWords.length > 0 && (
        <div className="score-breakdown__words">
          <span>Title words:</span>
          {x.titleWords.map((word, i) => (
            <span key={`${word.word}-${i}`} className={`score-breakdown__word${word.held ? ' score-breakdown__word--held' : ''}`} title={word.held ? (word.inHeadline ? 'In your resume’s opening line' : 'In your resume') : 'Not in your resume'}>
              {word.held ? '✓ ' : ''}{word.word}
            </span>
          ))}
        </div>
      )}
      {x.matchedWords.length > 0 && (
        <div className="score-breakdown__words">
          <span>Your words in the opportunity:</span>
          {x.matchedWords.map((word) => (
            <span key={word.word} className="score-breakdown__word score-breakdown__word--held" title={word.inTitle ? 'In the job title' : 'In the job text'}>
              {word.word}{word.inTitle ? ' (title)' : ''}
            </span>
          ))}
        </div>
      )}
    </>
  )
}

export function FreshBreakdown({ data }: { data: JobScoreBreakdown['fresh'] }) {
  const days = data.daysAgo
  return (
    <>
      <table className="score-breakdown__table">
        <tbody>
          <tr><th scope="row">Posted</th><td>{data.posted ? new Date(data.posted).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : 'Unknown'}</td></tr>
          {days !== null && <tr><th scope="row">Age</th><td>{days < 1 ? 'Under a day' : `${Math.floor(days)} days`}</td></tr>}
          <tr className="score-breakdown__sum"><th scope="row">Fresh score</th><td>{pct(data.score)}</td></tr>
        </tbody>
      </table>
      <p className="score-breakdown__note">
        {data.stale
          ? 'No scrape has seen this job for weeks, so it may be closed: no freshness credit.'
          : '100% in its first day, falling evenly to 80% at 30 days, 40% at 90 days and 15% at two years.'}
      </p>
    </>
  )
}
