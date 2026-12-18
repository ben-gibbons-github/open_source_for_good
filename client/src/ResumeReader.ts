import pdfWorkerSrc from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { pageText as pageLines, type PdfTextItem } from './pdfColumns'

// A two-column PDF read a column at a time (pdfColumns.columnOrder, 2026-10-17); VITE_RESUME_PDF_COLUMNS=false: off.
const PDF_COLUMNS = String(import.meta.env.VITE_RESUME_PDF_COLUMNS ?? 'true').toLowerCase() !== 'false'

// The PDF and Word readers (about 1 MB together) load only when a résumé is read, not with the first page (2026-10-06,
// first page load time).
async function pdfjs() {
  const lib = await import('pdfjs-dist')
  lib.GlobalWorkerOptions.workerSrc = pdfWorkerSrc
  return lib
}

function getFileExtension(fileName: string): string {
  const trimmed = String(fileName ?? '').trim().toLowerCase()
  const lastDot = trimmed.lastIndexOf('.')
  return lastDot >= 0 ? trimmed.slice(lastDot) : ''
}

function extractTextFromRtf(rawRtf: string): string {
  const input = String(rawRtf ?? '')
  const decoder = new TextDecoder('windows-1252')
  const punctuationMap: Record<string, string> = {
    emdash: '—',
    endash: '–',
    bullet: '•',
    lquote: '‘',
    rquote: '’',
    ldblquote: '“',
    rdblquote: '”',
  }
  const ignorableDestinations = new Set([
    'fonttbl',
    'colortbl',
    'stylesheet',
    'listtable',
    'listoverridetable',
    'generator',
    'info',
    'pict',
    'object',
    'objdata',
    'datastore',
    'themedata',
    'xmlnstbl',
    'xmlopen',
    'xmlattrname',
    'xmlattrvalue',
    'xmlclose',
  ])

  const groupIgnoreStack: boolean[] = [false]
  let output = ''
  let i = 0
  let skipAnsiFallback = 0
  let unicodeAnsiFallbackLength = 1
  let markNextGroupAsIgnorable = false
  let skipBinaryChars = 0

  const currentGroupIgnored = (): boolean => groupIgnoreStack[groupIgnoreStack.length - 1] === true
  const setCurrentGroupIgnored = (value: boolean): void => {
    groupIgnoreStack[groupIgnoreStack.length - 1] = value
  }

  while (i < input.length) {
    if (skipBinaryChars > 0) {
      skipBinaryChars -= 1
      i += 1
      continue
    }

    const ch = input[i]

    if (ch === '{') {
      const parentIgnored = currentGroupIgnored()
      groupIgnoreStack.push(parentIgnored || markNextGroupAsIgnorable)
      markNextGroupAsIgnorable = false
      i += 1
      continue
    }

    if (ch === '}') {
      if (groupIgnoreStack.length > 1) {
        groupIgnoreStack.pop()
      }
      i += 1
      continue
    }

    if (ch === '\\') {
      const next = input[i + 1]
      if (!next) {
        i += 1
        continue
      }

      if (next === '\\' || next === '{' || next === '}') {
        if (!currentGroupIgnored()) {
          output += next
        }
        i += 2
        continue
      }

      if (next === '*') {
        markNextGroupAsIgnorable = true
        i += 2
        continue
      }

      if (next === '\'') {
        const hex = input.slice(i + 2, i + 4)
        if (/^[0-9a-fA-F]{2}$/.test(hex) && !currentGroupIgnored()) {
          const byte = Number.parseInt(hex, 16)
          output += decoder.decode(new Uint8Array([byte]))
        }
        i += 4
        continue
      }

      if (/[a-zA-Z]/.test(next)) {
        let j = i + 1
        while (j < input.length && /[a-zA-Z]/.test(input[j])) {
          j += 1
        }
        const word = input.slice(i + 1, j)

        let sign = 1
        if (input[j] === '-') {
          sign = -1
          j += 1
        }

        let numberText = ''
        while (j < input.length && /\d/.test(input[j])) {
          numberText += input[j]
          j += 1
        }

        const hasNumber = numberText.length > 0
        const numberValue = hasNumber ? sign * Number.parseInt(numberText, 10) : null

        if (input[j] === ' ') {
          j += 1
        }

        if (word === 'par' || word === 'line') {
          if (!currentGroupIgnored()) {
            output += '\n'
          }
        } else if (word === 'tab') {
          if (!currentGroupIgnored()) {
            output += '\t'
          }
        } else if (word === 'u' && numberValue !== null) {
          if (!currentGroupIgnored()) {
            const normalized = numberValue < 0 ? 65536 + numberValue : numberValue
            output += String.fromCodePoint(normalized)
          }
          skipAnsiFallback = unicodeAnsiFallbackLength
        } else if (word === 'uc' && numberValue !== null) {
          unicodeAnsiFallbackLength = Math.max(0, numberValue)
        } else if (word === 'bin' && numberValue !== null) {
          skipBinaryChars = Math.max(0, numberValue)
        } else if (ignorableDestinations.has(word)) {
          setCurrentGroupIgnored(true)
        } else if (punctuationMap[word]) {
          if (!currentGroupIgnored()) {
            output += punctuationMap[word]
          }
        }

        i = j
        continue
      }

      if (!currentGroupIgnored()) {
        output += next
      }
      i += 2
      continue
    }

    if (skipAnsiFallback > 0) {
      skipAnsiFallback -= 1
      i += 1
      continue
    }

    if (!currentGroupIgnored()) {
      output += ch
    }
    i += 1
  }

  return output
    .replace(/\r\n?/g, '\n')
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .replace(/\b[0-9a-fA-F]{24,}\b/g, '')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n[;\s\u25cf\u25cb\u25a0]{6,}\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

async function extractTextFromPdf(file: File): Promise<string> {
  const arrayBuffer = await file.arrayBuffer()
  const loadingTask = (await pdfjs()).getDocument({ data: arrayBuffer })
  const pdf = await loadingTask.promise
  const pagesText: string[] = []

  for (let i = 1; i <= pdf.numPages; i += 1) {
    const page = await pdf.getPage(i)
    const textContent = await page.getTextContent()
    // Line by line, a two-column page a column at a time (pdfColumns.ts, 2026-10-17).
    const pageText = pageLines(textContent.items as PdfTextItem[], PDF_COLUMNS)

    if (pageText.length > 0) {
      pagesText.push(pageText)
    }
  }

  return pagesText.join('\n\n')
}

async function extractTextFromDocx(file: File): Promise<string> {
  const arrayBuffer = await file.arrayBuffer()
  const mammoth = (await import('mammoth')).default
  const result = await mammoth.extractRawText({ arrayBuffer })
  return String(result.value ?? '').trim()
}

/** ~2 pages of text — enough for resume matching without excess memory/token cost */
const RESUME_MAX_CHARS = 6000

function truncateResume(text: string): string {
  const trimmed = text.trim()
  return trimmed.length > RESUME_MAX_CHARS ? trimmed.slice(0, RESUME_MAX_CHARS) : trimmed
}

/** A PDF that gives fewer words than this was most likely scanned: its pages are pictures of text. */
const FEW_PDF_WORDS = 25

/**
 * A gentle note for a file the reader got almost nothing from, or '' (2026-10-17, the owner: "make sure it handles weird
 * resumes & weird pdf shapes"; agent/resume-improver-log.md round 7): a scanned PDF has no text to read, and until now
 * its upload just cleared itself without a word.
 */
export function resumeReadNotice(text: string, fileName: string): string {
  const words = text.trim() === '' ? 0 : text.trim().split(/\s+/).length
  if (words === 0) return "We couldn't read any text from this file. Is it a scanned image? Try a PDF with selectable text, or a Word or text copy."
  if (getFileExtension(fileName) === '.pdf' && words < FEW_PDF_WORDS) return 'We could only read a few words from this PDF. If it is a scanned image, a PDF with selectable text (or a Word or text copy) will match much better.'
  return ''
}

export async function extractTextFromFile(file: File): Promise<string> {
  const extension = getFileExtension(file.name)

  if (extension === '.txt') {
    return truncateResume(await file.text())
  }

  if (extension === '.rtf') {
    return truncateResume(extractTextFromRtf(await file.text()))
  }

  if (extension === '.pdf') {
    return truncateResume(await extractTextFromPdf(file))
  }

  if (extension === '.docx') {
    return truncateResume(await extractTextFromDocx(file))
  }

  throw new Error('Unsupported file type. Please upload .txt, .pdf, .docx, or .rtf')
}
