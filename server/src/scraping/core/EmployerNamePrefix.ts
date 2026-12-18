import type { ScrapedJob } from './ScrapedJob.js'

// Board artefacts before an employer's name (employer name cleanup, 2026-10-24). Employer AI is keyed by name, so
// "1004 Lehigh Valley Hospital" and "Lehigh Valley Hospital" were researched, scored and listed apart:
//
// - Jooble's and Adzuna's feeds pass on an employer's Workday company field with its entity or cost-centre number
//   ("0000050176 RBC Capital Markets, LLC", "001 University of Rochester", "6014-Janssen Biotech, Inc. Legal Entity").
//   Only the forms no real name takes are cut here: a number with a leading zero, one of 5+ digits (not a Canadian
//   numbered company: "0722767 B.C. Ltd." is a legal name) and J&J's "NNNN-Name Legal Entity". Shorter numbers are
//   often part of a name ("24 Hour Fitness", "1872 Consulting", "2020 Companies"): those are fixed by hand in
//   data/employer-renames.txt.
// - Adzuna's UK feed puts '. ' before some names (". Suffolk County Council").
// - Paylocity career pages put the customer's 5-6 digit company number in their title ("165673 - Kids' Food Basket").
// - Himalayas passes on a Singapore company's UEN ("200510503Z Thermo Fisher Scientific Pte. Ltd.").
// - Personio accounts number their companies for sorting ("01 Prinzing Elektrotechnik GmbH").
// - Any source: zero-width characters, and a whole name in one pair of quotes (EURES: "\"Poczta Polska Spółka Akcyjna\"").
// Applied to every job as it's saved (ScrapedJobsDb.ts), after the hand-made renames for the raw name.

const ZERO_WIDTH = /[​-‏⁠﻿]/g
const CANADIAN_NUMBERED = /^(?:ab ltd|b\.?\s?c\.?|ontario|alberta|canada|qu[eé]bec|nova scotia|manitoba|saskatchewan|new brunswick|yukon)\b/i
const FEED_CODE = /^(?:0\d+|\d{5,})(?:\s*-\s*|\s+)(?=[\p{L}(])/u
const JNJ_ENTITY = /^\d{4}-(.+?)\s+Legal Entity$/i
const PAYLOCITY_CODE = /^\d{5,6}(?:\s*-\s*|\s+)(?=\p{L})/u
const UEN_CODE = /^(?:\d{8,}[A-Z]|0\d+)\s+(?=[\p{L}(])/u
const PERSONIO_CODE = /^0\d\s+(?=\p{L})/u

function withoutCode(name: string, code: RegExp): string {
  const match = code.exec(name)
  if (!match) return name
  const rest = name.slice(match[0].length)
  return CANADIAN_NUMBERED.test(rest) ? name : rest
}

/** The employer name without the artefacts its source puts before it (the same text when there are none). */
export function cleanedEmployerName(componentName: string, name: string): string {
  let text = name.replace(ZERO_WIDTH, '').replace(/\s{2,}/g, ' ').trim()
  const quoted = /^"\s*([^"]+?)\s*"$/.exec(text)
  if (quoted) text = quoted[1]
  switch (componentName) {
    case 'Jooble':
    case 'JoobleV2':
    case 'Adzuna': {
      if (componentName === 'Adzuna') text = text.replace(/^\.+\s+(?=\S)/, '')
      const jnj = JNJ_ENTITY.exec(text)
      text = jnj ? jnj[1] : withoutCode(text, FEED_CODE)
      break
    }
    case 'Paylocity':
      text = withoutCode(text, PAYLOCITY_CODE)
      break
    case 'Himalayas':
      text = withoutCode(text, UEN_CODE)
      break
    case 'Personio':
      text = withoutCode(text, PERSONIO_CODE)
      break
  }
  text = text.trim()
  return text || name
}

/** The job with its employer name cleaned (the same job when there's nothing to clean). */
export function withCleanedEmployerName(componentName: string, job: ScrapedJob): ScrapedJob {
  if (typeof job.company_name !== 'string') return job
  const name = cleanedEmployerName(componentName, job.company_name)
  return name === job.company_name ? job : { ...job, company_name: name, scrapedEmployer: undefined }
}
