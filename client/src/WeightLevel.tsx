// A score weight's level on the search bar's tags (SearchTextEntry.tsx), as its multiple. 2026-10-17 (the owner: "in the
// search text, remove the on/off switch icons & replace with text: 0x, 0.5x 1x 1.5x 2x 2.5x 3x etc"): every level is text,
// to two decimals at most ("0x", "0.25x", "1x", "2.5x"); 0 shows muted.
export default function WeightLevel({ level }: { level: number }) {
  const shown = Number(level.toFixed(2))
  return (
    <span className={`search-tag__multiple${shown <= 0 ? ' search-tag__multiple--off' : ''}`} aria-label={`${shown} times`}>{shown}x</span>
  )
}
