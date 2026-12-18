/** A scorecard answer's writer as people read it: `claude-hand:e47e63` -> "Claude e47e63 (by hand)", `gemini-3.8-flash` -> "Gemini 3.8-flash". */
export function scorerLabel(by: string): string {
  if (by.startsWith('claude-hand')) {
    const reader = by.split(':')[1]
    return reader ? `Claude ${reader} (by hand)` : 'Claude (by hand)'
  }
  return by.replace(/^gemini-/i, 'Gemini ')
}
