// Helpers for "Read more" (ReadMore.tsx): where the Nth line of an element's text ends, and a summary's sentences.

/** The bottom of line `lines` of the element's text, in pixels from its top; null when the text has no more lines than that. */
export function cutAfterLines(element: HTMLElement, lines: number): number | null {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT)
  const range = document.createRange()
  const rects: DOMRect[] = []
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent?.trim()) continue
    range.selectNodeContents(node)
    rects.push(...Array.from(range.getClientRects()))
  }
  rects.sort((a, b) => a.top - b.top)
  const bottoms: number[] = []
  for (const rect of rects) {
    // A raised citation number sits on its line: a rect starts a new line only when its middle is below the last one.
    const last = bottoms.length - 1
    if (last < 0 || rect.top + rect.height / 2 > bottoms[last]) bottoms.push(rect.bottom)
    else bottoms[last] = Math.max(bottoms[last], rect.bottom)
  }
  return bottoms.length > lines ? bottoms[lines - 1] - element.getBoundingClientRect().top : null
}

const ABBREVIATION = /(?:^|[\s(])(?:[A-Z]|(?:[A-Za-z]\.)+[A-Za-z]|Inc|Corp|Co|Ltd|LLC|Dr|Mr|Mrs|Ms|Prof|St|Mt|Jr|Sr|No|vs|approx|Dept|Univ|Gov|Sen|Rep|Jan|Feb|Mar|Apr|Aug|Sept|Sep|Oct|Nov|Dec)\.$/

/** A summary's sentences, each keeping its citation markers. */
export function sentencesOf(text: string): string[] {
  const parts = text.split(/(?<=[.!?]["”’)]?(?:\s?\[\d+(?:\s*,\s*\d+)*\])*)\s+(?=["“‘(]?[A-Z0-9])|\n+/)
  const out: string[] = []
  for (const part of parts.map((p) => p.trim()).filter(Boolean)) {
    if (out.length && ABBREVIATION.test(out[out.length - 1])) out[out.length - 1] += ` ${part}`
    else out.push(part)
  }
  return out
}
