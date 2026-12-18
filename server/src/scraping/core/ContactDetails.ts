// Postings often name a recruiter with their email address and phone number. We don't republish
// those (they're personal data, and the original listing, one click away, has them): descriptions are
// stored and shown with each one replaced by a pointer to the listing.

export const CONTACT_PLACEHOLDER = '[see original listing]';

const EMAIL = /[A-Z0-9._%+-]+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)*\.[A-Z]{2,}/gi;
// "jane.doe (at) example (dot) org", "jane[at]example.de".
const OBFUSCATED_EMAIL = /[A-Z0-9._%+-]+\s*(?:\[at\]|\(at\)|\{at\}|\[@\]|\(@\))\s*[A-Z0-9-]+(?:\s*(?:\[dot\]|\(dot\)|\{dot\}|\.)\s*[A-Z0-9-]+)+/gi;
// Digits with the separators phone numbers use; a leading "+" or "(" belongs to the number. It may run straight into a
// word ("+1 (888) 680-5916Email", from text whose line break was lost), but not into more digits or a hyphen.
const NUMBER_RUN = /(?<![\w@/.:#-])[+(]?\d[\d\s().\-/]{5,}\d(?![\d-])/g;
const PHONE_WORD = /(?:\btel(?:ephone|efon|efono|éfono)?|\bphone|\bcall|\bmobile?|\bmob|\bcell|\bfax|\bwhatsapp|\btél(?:éphone)?|\btlf|\bpuh|\bring|電話|携帯|☎|📞)[^\d+\n]{0,25}$/i;
const DATE = /^(?:\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{2,4})$/;
// With or without the country code written as "1-" or "1 " (1-866-663-4735).
const US_NUMBER = /^(?:1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}$/;
const JAPAN_NUMBER = /^0\d{1,4}-\d{1,4}-\d{3,4}$/;
// A trunk "0" then groups: 030 1234567, 01632 960 001, 06-12-34-56-78.
const NATIONAL_NUMBER = /^0\d{1,5}(?:[\s/.-]\d{2,}){1,4}$/;

function looksLikePhone(candidate: string, before: string): boolean {
  const number = candidate.trim();
  const digits = number.replace(/\D/g, '').length;
  if (digits < 7 || digits > 15 || DATE.test(number)) return false;
  if (PHONE_WORD.test(before)) return true;
  if (digits < 8) return false;
  return number.startsWith('+') || US_NUMBER.test(number) || JAPAN_NUMBER.test(number) || (NATIONAL_NUMBER.test(number) && digits <= 12);
}

// What each email pattern can't match without. Each runs only on text holding its sign: run on every text with seven
// digits, the two (tried at every letter) took ~half the server's CPU while it saved jobs (profile 2026-10-10).
const OBFUSCATED_AT = /\[at\]|\(at\)|\{at\}|\[@\]|\(@\)/i;
const SEVEN_DIGITS = /(?:\d[\s().\-/]{0,2}){7}/;

/** The text with email addresses and phone numbers replaced by CONTACT_PLACEHOLDER. */
export function stripContactDetails(text: string): string {
  if (!text) return text;
  // The placeholder holds no digit, "@" or bracketed "at", so a replacement never gives a later pattern a sign it lacked.
  const hasAt = text.includes('@');
  const hasObfuscatedAt = OBFUSCATED_AT.test(text);
  const hasPhoneDigits = SEVEN_DIGITS.test(text);
  if (!hasAt && !hasObfuscatedAt && !hasPhoneDigits) return text;
  let result = text;
  if (hasAt) result = result.replace(EMAIL, CONTACT_PLACEHOLDER);
  if (hasObfuscatedAt) result = result.replace(OBFUSCATED_EMAIL, CONTACT_PLACEHOLDER);
  // The phone pattern is cheap: it still runs on any text with a sign, as it always has.
  return result
    .replace(NUMBER_RUN, (match, offset: number, whole: string) => {
      // An opening bracket that never closes is the text's, around the number: "(1-866-663-4735)".
      const lead = match.startsWith('(') && !match.includes(')') ? '(' : '';
      const run = match.slice(lead.length);
      // The run may have swallowed a trailing space or bracket; keep them.
      const trimmed = run.replace(/[\s(]+$/, '');
      const before = whole.slice(Math.max(0, offset - 40), offset + lead.length);
      return looksLikePhone(trimmed, before) ? lead + CONTACT_PLACEHOLDER + run.slice(trimmed.length) : match;
    });
}
