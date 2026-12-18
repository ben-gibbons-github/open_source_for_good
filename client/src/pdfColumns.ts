// A PDF page's text as lines, for the résumé reader (ResumeReader.ts). Dependency-free, so the résumé yardstick tools
// (python/experiments/tools/resume_weird_shapes.mjs, resume_pdf_roundtrip.mjs) read PDFs with this very code.

/** The fields of a pdf.js text item this reads (TextItem; marked-content items have no `str`). */
export interface PdfTextItem {
  str?: string
  transform?: number[]
  width?: number
  height?: number
  hasEOL?: boolean
}

// Two-column résumés (2026-10-17 night, the owner: "make sure it handles weird resumes & weird pdf shapes without harming
// it's current accuracy"; python/experiments/2026-10-17_resume_weird_shapes.ipynb, agent/resume-improver-log.md round 7):
// a page whose sidebar and main column are drawn row by row came out interleaved ("Milwaukee, WI OBJECTIVE",
// "Paychex Flex Payroll Specialist, a manufacturing ..."), and one drawn sidebar first read its skills before the
// person's summary. Now such a page is read one column at a time, the wider (main) one first. A gutter is an x that 5+
// lines have text on both sides of, the right side starting at that x on 80%+ of them, each side holding 15%+ of the
// page's text, and that almost no text crosses; text above the first two-sided line (a name across the page) comes first.
// On the yardstick's 325 single-column PDFs (printed by cupsfilter) and its single-column, table and hyphenated PDFs it
// finds no gutter, so they read as before. VITE_RESUME_PDF_COLUMNS=false: off.
export function columnOrder<T extends PdfTextItem>(items: T[]): T[] {
  const boxes = items
    .filter((it) => typeof it.str === 'string' && it.str.trim() !== '' && Array.isArray(it.transform))
    .map((it) => ({ it, x: Number(it.transform![4]), y: Number(it.transform![5]), w: Math.abs(Number(it.width) || 0) }))
  if (boxes.length < 12) return items
  const starts = [...new Set(boxes.map((b) => Math.round(b.x)))].sort((a, b) => a - b)
  let best: { s: number; both: number; rows: Map<number, { l: boolean; r: boolean }> } | null = null
  for (const s of starts) {
    if (s < 60) continue
    const crossing = boxes.filter((b) => b.x < s - 2 && b.x + b.w > s + 2).length
    if (crossing > Math.max(2, boxes.length * 0.05)) continue
    // Per line, where its text right of s starts: a column starts at the same x on nearly every line with text on both
    // sides, where the last words of ragged single-column text start anywhere (and text drawn word by word crosses no
    // single x, so the crossing test alone can't tell).
    const rows = new Map<number, { l: boolean; r: boolean; start: number }>()
    for (const b of boxes) {
      const key = Math.round(b.y)
      const r = rows.get(key) ?? { l: false, r: false, start: Infinity }
      if (b.x + b.w <= s + 2) r.l = true
      else if (b.x >= s - 2) { r.r = true; r.start = Math.min(r.start, b.x) }
      rows.set(key, r)
    }
    const sided = [...rows.values()].filter((r) => r.l && r.r)
    const both = sided.filter((r) => Math.abs(r.start - s) <= 3).length
    if (both < 5 || both < sided.length * 0.8) continue
    let leftChars = 0
    let rightChars = 0
    for (const b of boxes) {
      const n = String(b.it.str).length
      if (b.x + b.w <= s + 2) leftChars += n
      else if (b.x >= s - 2) rightChars += n
    }
    if (Math.min(leftChars, rightChars) < 0.15 * (leftChars + rightChars)) continue
    if (!best || both > best.both) best = { s, both, rows }
  }
  if (!best) return items
  const gutter = best
  const topBoth = Math.max(...boxes.filter((b) => { const r = gutter.rows.get(Math.round(b.y)); return Boolean(r?.l && r.r) }).map((b) => b.y))
  const head: T[] = []
  const left: T[] = []
  const right: T[] = []
  for (const b of boxes) {
    if (b.y > topBoth + 1 || (b.x < gutter.s - 2 && b.x + b.w > gutter.s + 2)) head.push(b.it)
    else if (b.x + b.w <= gutter.s + 2) left.push(b.it)
    else right.push(b.it)
  }
  // The wider column first: a résumé's main column (summary, experience) is wider than its sidebar (contact, skills).
  const width = (list: T[]) => list.length
    ? Math.max(...list.map((it) => Number(it.transform![4]) + Math.abs(Number(it.width) || 0))) - Math.min(...list.map((it) => Number(it.transform![4])))
    : 0
  return width(right) > width(left) ? [...head, ...right, ...left] : [...head, ...left, ...right]
}

/**
 * A page's text, line by line (2026-10-17, the owner: a PDF résumé's match topped out at 33%): the server reads a résumé
 * line by line (resumeHeadline.ts), and a page joined into one line holding the email address was read as a contact
 * line, so its headline was lost. A new line where pdf.js marks one (hasEOL) or the text moves down. With `columns`, a
 * two-column page is read a column at a time first (columnOrder).
 */
export function pageText(items: PdfTextItem[], columns = true): string {
  const lines: string[] = []
  let line = ''
  let lastY: number | null = null
  for (const item of columns ? columnOrder(items) : items) {
    if (typeof item.str !== 'string') continue
    const text = String(item.str ?? '')
    const y = Array.isArray(item.transform) ? Number(item.transform[5]) : null
    const height = Math.abs(Number(item.height) || 0)
    if (lastY !== null && y !== null && text.trim() !== '' && Math.abs(y - lastY) > Math.max(2, height * 0.5)) {
      lines.push(line)
      line = ''
    }
    line += line && text && !/\s$/.test(line) && !/^\s/.test(text) ? ` ${text}` : text
    if (text.trim() !== '' && y !== null) lastY = y
    if (item.hasEOL) {
      lines.push(line)
      line = ''
    }
  }
  lines.push(line)
  return lines.map((l) => l.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n').trim()
}
