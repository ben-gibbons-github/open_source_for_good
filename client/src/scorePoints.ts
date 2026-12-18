/**
 * Points as shown in the score breakdowns: "+6.2", or "0.0". Every answer adds to a score and none takes away (the
 * server's shares are never negative; a negative here would be a bug, shown as 0.0).
 */
export function signedPoints(points: number): string {
  const rounded = Math.max(0, Math.round(points * 10) / 10)
  return `${rounded > 0 ? '+' : ''}${rounded.toFixed(1)}`
}

/** up or flat: the colour for some points. */
export function pointsTone(points: number): 'up' | 'flat' {
  return points >= 0.05 ? 'up' : 'flat'
}
