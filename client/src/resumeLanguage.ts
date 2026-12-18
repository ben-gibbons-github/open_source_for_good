// Whether a résumé looks like it isn't in English (2026-10-18; agent/resume-improver-log.md round 8-9,
// python/experiments/2026-10-18_resume_headings.ipynb section 5). The site's jobs are matched in English, and the search
// lifts a résumé's best match to the top of the scale (the owner: relative scores), so a Spanish or French résumé that
// fits no US job still showed 100% matches. The scores stay as they are; the résumé chooser says why they may be weak.
// Dependency-free, so the yardstick test (resumeLanguage.test.mjs) reads this very code.

// Common function words, leaving out ones English shares or that turn up in English résumés (a, in, so, die,
// war, man, son, no, me).
const ENGLISH = new Set('the and of to for with on at by from as is are was were be my our we you your this that it or not have has had will can all into over per which their they been'.split(' '))
const OTHER: Record<string, Set<string>> = {
  es: new Set('de la que el en y los del se las por un para con una su al lo como más pero sus ya este porque esta entre cuando muy sin sobre también hasta hay donde desde todo durante todos les ni otros ese eso ante ellos esto antes algunos unos otro otras otra él tanto esa estos mucho nada muchos cual poco ella estar estas'.split(' ')),
  fr: new Set('de la le et les des en un une du que qui dans pour pas sur au avec ce il par plus ne se sont mais ou sa ses aux nous vous je mon ma mes dont été être leur leurs cette ces chez'.split(' ')),
  de: new Set('der das und den von zu mit sich des auf für ist im dem nicht ein eine als auch es werden aus er hat dass sie nach bei um sind noch wie einem über einen zum haben nur oder aber vor zur bis mehr durch ich mein meine'.split(' ')),
  pt: new Set('de que não do da em um para é com uma os se na por mais dos como mas foi ao ele das tem à seu sua ou ser quando muito há nos já está eu também só pelo pela'.split(' ')),
  it: new Set('di che il la per un è del non una si da con lo dei come ma più al della nel anche delle sono gli ha alla ho io'.split(' ')),
}
/** English function words under this share of the words, */
export const ENGLISH_UNDER = 0.03
/** and another language's at least this share: the résumé looks like it isn't in English. */
export const OTHER_OVER = 0.08

/** The language a résumé seems to be in when it isn't English ('es', 'fr', 'de', 'pt', 'it'), or ''. Under 30 words: ''. */
export function nonEnglishLanguage(text: string): string {
  const words = String(text ?? '').normalize('NFKC').toLowerCase().match(/[a-zà-öø-ÿ]+/g) ?? []
  if (words.length < 30) return ''
  let english = 0
  for (const word of words) if (ENGLISH.has(word)) english += 1
  if (english / words.length >= ENGLISH_UNDER) return ''
  let best = ''
  let bestShare = 0
  for (const [language, set] of Object.entries(OTHER)) {
    let count = 0
    for (const word of words) if (set.has(word)) count += 1
    if (count / words.length > bestShare) { bestShare = count / words.length; best = language }
  }
  return bestShare >= OTHER_OVER ? best : ''
}

/** The résumé chooser's note for a résumé that isn't in English, or ''. */
export function resumeLanguageNotice(text: string): string {
  return nonEnglishLanguage(text)
    ? "Your résumé doesn't look like it's in English. Jobs here are matched in English, so these matches may be weaker than their scores suggest; an English copy will match better."
    : ''
}
