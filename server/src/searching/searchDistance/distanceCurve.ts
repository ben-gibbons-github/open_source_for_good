// How a job's distance from the searcher becomes its location score (2026-10-19, the owner: "location search isn't quite
// filtering the way I'd like ... run some tests on the scoring bands"; then "don't region lock jobs, but do make the falloff
// steeper"). The old curve, (100 - sqrt(km)) / 100, gave a Seattle searcher 0.85 for Portland (233 km), 0.67 for San
// Francisco and 0.47 for Austin (python/experiments/tools/location_bands.mts), so jobs no one could commute to ranked with
// local ones. Now a commute-shaped falloff with a floor: nothing is cut off, far jobs just rank low.
//   10 km 0.96 · 25 km 0.81 · 50 km 0.53 · 100 km 0.24 · 233 km 0.09 · 1,100 km 0.05 (the floor)
// LOCATION_CURVE=legacy restores the old curve.

const LEGACY = String(process.env.LOCATION_CURVE ?? '').toLowerCase() === 'legacy'
/** Half the score is gone at this distance. */
export const DISTANCE_HALF_KM = Number(process.env.LOCATION_HALF_KM ?? 50)
/** What any distance still earns, so no job is shut out by distance alone. */
export const DISTANCE_FLOOR = Number(process.env.LOCATION_FLOOR ?? 0.05)

/** The location score (0-1) of a job `km` away, before any different-country cut. */
export function distanceScore(km: number): number {
  if (!Number.isFinite(km) || km < 0) return DISTANCE_FLOOR
  if (LEGACY) return Math.max(0, Math.min(1, (100 - Math.sqrt(km)) / 100))
  return DISTANCE_FLOOR + (1 - DISTANCE_FLOOR) / (1 + (km / DISTANCE_HALF_KM) ** 2)
}

/** The curve in words, for the job tray. */
export function distanceCurveWords(km: number): string {
  return LEGACY
    ? `clamp((100 - sqrt(${km.toFixed(2)} km)) / 100, 0, 1)`
    : `${DISTANCE_FLOOR} + ${(1 - DISTANCE_FLOOR).toFixed(2)} / (1 + (${km.toFixed(1)} km / ${DISTANCE_HALF_KM} km)²)`
}
