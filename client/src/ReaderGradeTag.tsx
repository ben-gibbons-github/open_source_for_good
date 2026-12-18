/**
 * Dev client only: the blind readers' averaged grades beside the scores (the owner, 2026-10-15: "add the vibe grades to the
 * job tiles on the dev server"). The server sends `readerGrade` only when it isn't the live site.
 */
export interface ReaderGrade { overall: number; impact: number; org: number; qol: number; readings: number; basis?: string }
export default function ReaderGradeTag({ grade, always = false }: { grade?: ReaderGrade; /** Employer cards: show a placeholder when the employer has no vibe grade yet. */ always?: boolean }) {
  if (!import.meta.env.DEV) return null
  if (!grade) return always ? <div className="scored-by-tag reader-grade-tag" title="No blind reader has graded this employer yet (dev only)">Vibe: not graded yet</div> : null
  const label = `Vibe${grade.basis === 'quick' ? ' (quick)' : ''} ${Math.round(grade.overall)} · impact ${Math.round(grade.impact)} · org ${Math.round(grade.org)} · QoL ${Math.round(grade.qol)}`
  const title = `${label} (average of ${grade.readings} blind reading${grade.readings === 1 ? '' : 's'}; dev only)`
  return <div className="scored-by-tag reader-grade-tag" title={title}>{label}</div>
}
