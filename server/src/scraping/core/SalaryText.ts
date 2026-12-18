// Pay stated in a posting's text: "$120,000 - $150,000 per year", "£25k-£30k", "€18,50 pro Stunde",
// "Salary: 45.000 - 55.000 EUR". A figure counts only next to a pay word ("salary", "pay range",
// "Gehalt", ...) or an explicit period ("/hr", "per annum"), never beside words like revenue, bonus
// or 401(k), and only when it is plausible for its period.

export type SalaryPeriod = 'hour' | 'day' | 'week' | 'month' | 'year';

export interface TextSalary {
  min: number;
  max: number;
  currency: string;
  period: SalaryPeriod;
}

// Rough US dollars per unit, only to judge whether an amount is plausible for its period.
export const USD_PER_UNIT: Record<string, number> = {
  USD: 1, CAD: 0.73, AUD: 0.66, NZD: 0.6, SGD: 0.74, HKD: 0.128, GBP: 1.27, EUR: 1.08, CHF: 1.12, INR: 0.012,
  JPY: 0.0067, SEK: 0.095, NOK: 0.094, DKK: 0.145, PLN: 0.25, MXN: 0.055, ZAR: 0.055, TWD: 0.031, CNY: 0.14,
  MYR: 0.22, BRL: 0.18, KRW: 0.00073, IDR: 0.000062, PHP: 0.017, THB: 0.028, VND: 0.00004, AED: 0.27, SAR: 0.27, ILS: 0.27,
  TRY: 0.03, CZK: 0.043, HUF: 0.0027, RON: 0.22, BGN: 0.55, NGN: 0.00065, KES: 0.0077, EGP: 0.02, COP: 0.00025, CLP: 0.00105,
  ARS: 0.001, PEN: 0.27, ISK: 0.0073,
};

// Currencies whose countries quote pay by the month (euro, Swiss franc, Nordic and central European currencies).
const MONTHLY_PAY_CURRENCIES = new Set(['EUR', 'CHF', 'SEK', 'NOK', 'DKK', 'PLN', 'CZK', 'HUF', 'RON', 'BGN', 'ISK']);

// Plausible pay per period, in US dollars.
const PERIOD_BOUNDS: Record<SalaryPeriod, [number, number]> = {
  hour: [5, 400],
  day: [40, 3_000],
  week: [150, 15_000],
  month: [400, 60_000],
  year: [8_000, 1_500_000],
};

const PREFIX_CURRENCY: Array<[RegExp, string]> = [
  [/^(?:US\$|USD)/i, 'USD'], [/^(?:CA\$|C\$|CAD)/i, 'CAD'], [/^(?:AU\$|A\$|AUD)/i, 'AUD'], [/^(?:NZ\$|NZD)/i, 'NZD'],
  [/^(?:S\$|SGD)/i, 'SGD'], [/^(?:HK\$|HKD)/i, 'HKD'], [/^(?:£|GBP)/i, 'GBP'], [/^(?:€|EUR)/i, 'EUR'], [/^CHF/i, 'CHF'],
  [/^(?:₹|INR|Rs\.?)/i, 'INR'], [/^(?:CN¥|CNY|RMB)/i, 'CNY'], [/^(?:¥|JPY)/i, 'JPY'], [/^\$/, '$'],
];
const SUFFIX_CURRENCY: Array<[RegExp, string]> = [
  [/^(?:€|EUR|euros?)/i, 'EUR'], [/^(?:£|GBP)/i, 'GBP'], [/^(?:USD|dollars?)/i, 'USD'], [/^CHF/i, 'CHF'], [/^(?:zł|PLN)/i, 'PLN'],
  [/^SEK/i, 'SEK'], [/^NOK/i, 'NOK'], [/^DKK/i, 'DKK'], [/^(?:kr|kronor|kroner)/i, 'kr'], [/^(?:円|JPY)/i, 'JPY'], [/^(?:CAD)/i, 'CAD'], [/^(?:AUD)/i, 'AUD'],
];

const NUMBER = String.raw`\d{1,3}(?:[.,   ']\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?`;
const PREFIX = String.raw`US\$|USD\s?\$?|CA\$|C\$|CAD\s?\$?|AU\$|A\$|AUD\s?\$?|NZ\$|NZD\s?\$?|S\$|SGD\s?\$?|HK\$|HKD\s?\$?|\$|£|GBP\s?£?|€|EUR\s?€?|CHF\s?|₹|INR\s?|Rs\.?\s?|CN¥|CNY\s?|RMB\s?|¥|JPY\s?`;
const SUFFIX = String.raw`€|EUR\b|euros?\b|£|GBP\b|USD\b|dollars?\b|CHF\b|zł|PLN\b|SEK\b|NOK\b|DKK\b|kr\b\.?|kronor\b|kroner\b|円|JPY\b|CAD\b|AUD\b`;
const THOUSANDS = String.raw`\s?[kK](?![a-zA-Z])`;
const RANGE_SEPARATOR = String.raw`(?:\s*(?:-|–|—|~)\s*|\s+(?:to|bis|und|à|au|a|et|and|through|y|e|tot)\s+|\s+en\s+(?=€|EUR\b))`;

// A figure with its currency before it ("$120k") or after it ("45.000 €"), optionally followed by the
// other end of a range ("- $150k", "to 150,000", "- 55.000 €").
// Figures and currency words never start inside a word or number ("heures 35" is not "Rs 35"), but a currency sign can
// follow a word with no space ("up to$33/hour", "Buffalo, NY$16.00"), unless the word is another dollar's code ("NT$230",
// "RD$250", "CI$60,000": Taiwan, Dominican and Cayman dollars).
const OTHER_DOLLARS = String.raw`(?<!\b(?:NT|RD|CI|R|MX|J|TT|BZ|EC|BD|FJ|BB|BS|GY|KY|LR|SR|TV|Z))`;
const MONEY = new RegExp(
  String.raw`(?:(?<![\p{L}\p{N}.,])|(?<=\p{L})${OTHER_DOLLARS}(?=[$£€]))(?:(?<pre>${PREFIX})\s?(?<num>${NUMBER})(?<k>${THOUSANDS})?(?:\s?(?<post1>${SUFFIX}))?|(?<bareNum>${NUMBER})(?<bareK>${THOUSANDS})?\s?(?<post>${SUFFIX}))` +
  String.raw`(?:${RANGE_SEPARATOR}(?:${PREFIX})?\s?(?<num2>${NUMBER})(?<k2>${THOUSANDS})?(?:\s?(?<post2>${SUFFIX}))?)?`,
  'giu',
);
// A range whose currency follows only the second figure: "3.000 - 4.000 €", "45,000 to 55,000 EUR".
const SUFFIX_RANGE = new RegExp(
  String.raw`(?<![\p{L}\p{N}.,])(?<num>${NUMBER})(?<k>${THOUSANDS})?${RANGE_SEPARATOR}(?<num2>${NUMBER})(?<k2>${THOUSANDS})?\s?(?<post2>${SUFFIX})`,
  'giu',
);

// German and Dutch build pay words into compounds: Mindestentgelt, Bruttogehalt, basissalaris, maandsalaris, jaarloon (EURES,
// 2026-10-06: about 6% of its ads state pay this way).
const PAY_WORDS = /\b(?:[a-zäöüß]*(?:gehalt|entgelt)|(?:basis|maand|jaar|uur|start|bruto|netto)(?:salaris|loon)|salary|salaries|pay|paid|compensation|wage|wages|rate|range|base|earn|earning|earnings|stipend|ote|remuneration|income|hourly|annual|annually|per annum|package|gehalt|vergütung|verdienst|lohn|entgelt|bruttojahresgehalt|salaire|rémunération|rémunéré|salario|sueldo|retribución|loon|salaris|lön|lönen|lønn|løn|palkka|månadslön|timlön|stipendio|retribuzione|wynagrodzenie|salário)\b/i;
// Money that isn't pay, just before a figure ("sign-on bonus of $5,000") or right after it ("$5,000 bonus").
const NOT_PAY_BEFORE = /\b(?:one[- ]time|one[- ]off|revenues?|funding|raised|valuation|valued|bonus|bonuses|sign[- ]?on|signing|referral|relocation|tuition|reimburs\w*|401\s?\(?k|gift|stock|equity|budgets?|assets|aum|arr|fees?|deductibles?|donations?|grants?|awards?|prizes?|prices?|investments?|allowance|discount|per employee|per diem|parking|meals?|save|saves|saved|saving|savings|you(?:'ll)? pay(?!\s*(?:rate|range)?\s*:)|co-?pays?|umsatz|chiffre d'affaires)\b/i;
const NOT_PAY_AFTER = /^\s?(?:\+\s?)?(?:in\s+|of\s+)?(?:sign[- ]?on|signing|bonus|referral|relocation|tuition|gift|credit|reimburs|allowance|stipend|budget|funding|revenue|in sales|in assets|grant|award|prize|per employee|per diem)/i;
// A not-pay word belongs to another figure when a clause break and a pay word, or another amount, come between it and this
// one: "a $1,500 sign-on bonus, along with an hourly rate of $22", "performance-based bonus: Annual Base Salary: $110,000",
// "Sign-on bonus: $15,000 Up to $48.44 per hour" (the salaries yardstick's misses, 2026-10-05). "bonus pay of $5,000" and
// "relocation package of $10,000" have no break: still not pay.
const CLAUSE_BREAK = /[,;:.!?)\n]|\b(?:and|with|plus)\b/i;
const AMOUNT = /(?:[$£€¥₹]|\b(?:USD|EUR|GBP)\b)\s?\d/i;
// A capitalised pay label starts a field of its own, even glued to the word before it as stripped markup leaves it: "401k
// Salary: $90K", "Per Diem/As Needed/PRNCompensation: $19.00 per Hour" (2026-10-06).
const PAY_LABEL = /(?:Salary|Salaries|Compensation|Pay|Wages?|Hourly Rate|Pay Rate|Rate of Pay)(?: Range)?\s*:/;
// A sentence that ended before an hourly rate: "SIGN-ON BONUS AVAILABLE FOR THIRD SHIFT! $20 per hour" (2026-10-06).
const SENTENCE_END = /[.!?](?:\s|$)/;
function notPayBefore(before: string, hourly = false): boolean {
  const last = [...before.matchAll(new RegExp(NOT_PAY_BEFORE.source, 'gi'))].at(-1);
  if (!last) return false;
  const rest = before.slice((last.index ?? 0) + last[0].length);
  if (AMOUNT.test(rest) || PAY_LABEL.test(rest) || (hourly && SENTENCE_END.test(rest))) return false;
  const payAt = rest.search(PAY_WORDS);
  return !(payAt >= 0 && CLAUSE_BREAK.test(rest.slice(0, payAt)));
}
// What a stated range with no pay word mustn't sit beside: a cost to the worker, not pay.
const COST_NEAR = /\b(?:accommodation|housing|rent|lodging|deposit|costs?|charges?|per night|nightly)\b/i;
// "€1300 gross per month", "$2,500 - $4,500 USD GROSS per month": the period after a gross or net.
const GROSS_OR_NET = /^\W{0,4}(?:gross|net|brutto|bruto|netto|before tax(?:es)?|pre-?tax)\b/i;
const MAGNITUDE_AFTER = /^\s?(?:m\b|mm\b|mn\b|b\b|bn\b|million|billion|trillion|mio|mrd|milliard)/i;

// German "im Monat", "je Stunde", "in der Woche", Dutch "in de maand" too (2026-10-06: "8.200 bis 10.800 € brutto im Monat"
// had been read as a year's pay).
const PERIOD_AFTER: Array<[RegExp, SalaryPeriod]> = [
  [/^\s?\/\s?u\b/i, 'hour'],
  [/^\W{0,4}(?:\/\s?|per\s+|an?\s+|each\s+|pro\s+|par\s+|por\s+|la\s+|l'|de l'|im\s+|je\s+|in\s+der\s+|in\s+de\s+)?(?:hour|hr|hrs|h|hourly|stunde|std|stundenlohn|heure|hora|uur|timme)\b/i, 'hour'],
  [/^\W{0,4}(?:\/\s?|per\s+|an?\s+|pro\s+|par\s+|por\s+|am\s+|je\s+|in\s+der\s+|in\s+de\s+)?(?:day|daily|tag|jour|día|dag)\b/i, 'day'],
  [/^\W{0,4}(?:\/\s?|per\s+|an?\s+|pro\s+|par\s+|por\s+|am\s+|je\s+|in\s+der\s+|in\s+de\s+)?(?:week|wk|weekly|woche|semaine|semana)\b/i, 'week'],
  [/^\W{0,4}(?:\/\s?|per\s+|an?\s+|pro\s+|par\s+|por\s+|al\s+|im\s+|je\s+|in\s+de\s+)?(?:month|mo|mth|monthly|monat|monatlich|mois|mensuel|mes|mensual|maand|månad|pcm)\b/i, 'month'],
  [/^\W{0,4}(?:\/\s?|per\s+|an?\s+|pro\s+|par\s+|por\s+|al\s+|im\s+|je\s+|in\s+de\s+)?(?:year|yr|annum|annual|annually|jahr|jährlich|an\b|annuel|año|anual|jaar|år|pa\b|p\.a\.?)/i, 'year'],
];
const PERIOD_BEFORE: Array<[RegExp, SalaryPeriod]> = [
  [/\b(?:hourly|per hour|stundenlohn|taux horaire|uurloon)\b/i, 'hour'],
  [/\b(?:daily rate|day rate|tagessatz)\b/i, 'day'],
  [/\b(?:weekly)\b/i, 'week'],
  [/\b(?:monthly|monatlich(?:e[nrms]?)?|monatsgehalt|monatsentgelt|salaire mensuel|mensual|maandsalaris|maandloon)\b/i, 'month'],
  [/\b(?:annual|annually|yearly|per year|per annum|jahresgehalt|salaire annuel|anual|jaarloon|jaarsalaris)\b/i, 'year'],
];

/** "120,000" -> 120000, "45.000,50" -> 45000.5, "18.50" -> 18.5, "45 000" -> 45000. */
export function parseAmount(raw: string): number {
  let text = raw.replace(/[   ']/g, '');
  const lastDot = text.lastIndexOf('.');
  const lastComma = text.lastIndexOf(',');
  if (lastDot >= 0 && lastComma >= 0) {
    const decimal = lastDot > lastComma ? '.' : ',';
    text = text.split(decimal === '.' ? ',' : '.').join('');
    text = text.replace(decimal, '.');
  } else if (lastComma >= 0 || lastDot >= 0) {
    const separator = lastComma >= 0 ? ',' : '.';
    // Groups of exactly three digits are thousands ("45.000"); anything else is a decimal ("18,50").
    text = new RegExp(`^\\d{1,3}(\\${separator}\\d{3})+$`).test(text) ? text.split(separator).join('') : text.replace(separator, '.');
  }
  return Number(text);
}

interface LocalCurrencies {
  dollar: string;
  krone: string;
}

function currencyFrom(prefix: string | undefined, suffix: string | undefined, local: LocalCurrencies): string | null {
  const pre = prefix?.trim();
  const post = suffix?.trim();
  const found = post ? SUFFIX_CURRENCY.find(([pattern]) => pattern.test(post))?.[1] ?? null : null;
  const fromSuffix = found === 'kr' ? local.krone : found;
  const dollarCurrency = local.dollar;
  if (pre) {
    const found = PREFIX_CURRENCY.find(([pattern]) => pattern.test(pre))?.[1];
    // "$234,000 CAD": the code says which dollar.
    if (found === '$') return fromSuffix ?? dollarCurrency;
    if (found) return found;
  }
  return fromSuffix;
}

/** Which dollar a bare "$" means, from the job's location. */
/** Which krone "kr" means, from the job's location. */
function kroneCurrencyForLocation(location: string | undefined): string {
  const text = String(location ?? '');
  if (/\b(?:norway|norge)\b/i.test(text)) return 'NOK';
  if (/\b(?:denmark|danmark)\b/i.test(text)) return 'DKK';
  return 'SEK';
}

export function dollarCurrencyForLocation(location: string | undefined): string {
  const text = String(location ?? '');
  if (/\bcanada\b|\b(?:ontario|quebec|québec|british columbia|alberta|manitoba|saskatchewan|nova scotia|new brunswick|newfoundland)\b|,\s*(?:ON|BC|AB|QC|MB|SK|NS|NB|NL|PE)\b/i.test(text)) return 'CAD';
  if (/\baustralia\b|\b(?:new south wales|queensland|tasmania)\b/i.test(text) || /\b(?:NSW|VIC|QLD|TAS|ACT)\b/.test(text)) return 'AUD';
  if (/\bnew zealand\b|\baotearoa\b/i.test(text)) return 'NZD';
  if (/\bsingapore\b/i.test(text)) return 'SGD';
  if (/\bhong kong\b/i.test(text)) return 'HKD';
  // "New Mexico" is a US state (2026-10-06: its jobs' dollars had been read as pesos and dropped as implausible).
  if (/(?<!\bnew\s)\bmexico\b|\bméxico\b/i.test(text)) return 'MXN';
  return 'USD';
}

function withinBounds(amount: number, currency: string, period: SalaryPeriod): boolean {
  const rate = USD_PER_UNIT[currency];
  if (!rate) return false;
  const [low, high] = PERIOD_BOUNDS[period];
  const usd = amount * rate;
  return usd >= low && usd <= high;
}

/** An amount plausible as an hour's pay and as nothing longer (under a day's floor). */
function onlyAnHour(amount: number, currency: string): boolean {
  return withinBounds(amount, currency, 'hour') && (USD_PER_UNIT[currency] ?? 0) * amount < PERIOD_BOUNDS.day[0];
}

function periodAfter(text: string): SalaryPeriod | null {
  const plainer = text.replace(GROSS_OR_NET, '');
  return PERIOD_AFTER.find(([pattern]) => pattern.test(plainer))?.[1] ?? null;
}

function periodBefore(text: string): SalaryPeriod | null {
  let found: { period: SalaryPeriod; at: number } | null = null;
  for (const [pattern, period] of PERIOD_BEFORE) {
    const global = new RegExp(pattern.source, 'gi');
    for (const match of text.matchAll(global)) {
      if (!found || match.index > found.at) found = { period, at: match.index };
    }
  }
  return found?.period ?? null;
}

interface Candidate extends TextSalary {
  index: number;
  isRange: boolean;
}

function scale(raw: string, thousands: string | undefined): number {
  const amount = parseAmount(raw);
  return thousands ? amount * 1000 : amount;
}

function readCandidate(text: string, match: RegExpMatchArray, local: LocalCurrencies): Candidate | null {
  const groups = match.groups ?? {};
  const start = match.index ?? 0;
  const end = start + match[0].length;
  const firstRaw = groups.num ?? groups.bareNum;
  const firstK = groups.k ?? groups.bareK;
  if (!firstRaw) return null;
  const after = text.slice(end, end + 40);
  // A bare "$" names the local dollar, unless the text says USD just after it: "$1,800 - $2,300 per month (Gross in USD)" for a
  // job in Mexico (2026-10-06).
  const statedUsd = groups.pre?.trim() === '$' && !(groups.post1 ?? groups.post ?? groups.post2) && /\bUSD\b|\bUS dollars?\b/i.test(after);
  const currency = statedUsd ? 'USD' : currencyFrom(groups.pre, groups.post1 ?? groups.post ?? groups.post2, local);
  if (!currency) return null;

  if (MAGNITUDE_AFTER.test(after)) return null;
  const before = text.slice(Math.max(0, start - 150), start);
  // Also past the figure's unit: "$50/day per diem", "$500/month allowance".
  // And "$5,000 annually in tuition reimbursement" (but not "$125,000 Annual Bonus: 20%", the next item's name).
  const afterUnit = after.replace(/^\W{0,4}(?:(?:\/\s?|per\s+|an?\s+)?(?:hour|hr|day|week|month|year)\b|(?:hourly|daily|weekly|monthly|yearly|annually)(?=\s+(?:in|of)\s))/i, '');
  if (notPayBefore(before.slice(-40), periodAfter(after) === 'hour') || NOT_PAY_AFTER.test(after) || NOT_PAY_AFTER.test(afterUnit)) return null;
  // "401(k)" and "$5k bonus" style figures already fail; percentages never count.
  if (/^\s?%/.test(after)) return null;

  let min = scale(firstRaw, firstK);
  let max = min;
  const isRange = Boolean(groups.num2);
  if (groups.num2) {
    max = scale(groups.num2, groups.k2);
    // "$120-150k": the thousands apply to both ends.
    if (groups.k2 && !firstK && min < 1000 && min * 1000 <= max) min *= 1000;
  }
  if (!Number.isFinite(min) || !Number.isFinite(max) || min <= 0 || max <= 0) return null;
  // "$220,000 – $180,000 Annually", "$28.00 - $22.00 per hour": the same range written high to low (2026-10-06).
  if (max < min) [min, max] = [max, min];
  if (max / min > 5) return null;

  // A bare period word after the figure that it can't be gives way to its own label just before it: in "Hourly pay: $38.00
  // Annual Cash Bonus" the "Annual" begins the next phrase (2026-10-06). "£25 - £55 per month" keeps its "per month".
  const labelled = periodBefore(before.slice(-80));
  const ownLabel = periodBefore(before.slice(-25));
  const fits = (period: SalaryPeriod | null) => period !== null && withinBounds(min, currency, period) && withinBounds(max, currency, period);
  const statedAfter = periodAfter(after);
  const bareWord = /^\W{0,4}(?:hourly|daily|weekly|monthly|yearly|annual|annually)\b/i.test(after);
  const stated = statedAfter && bareWord && !fits(statedAfter) && fits(ownLabel) ? ownLabel : statedAfter;
  const explicit = stated ?? labelled;
  const hasPayWord = PAY_WORDS.test(before) || PAY_WORDS.test(after.slice(0, 30));
  // Without a pay word only a rate written with its unit ("$22/hr", "$135/day": a substitute teacher's day rate) or a figure
  // in the title line counts.
  const titleEnd = text.indexOf('\n');
  const inTitleLine = start < (titleEnd === -1 ? 200 : Math.min(titleEnd, 200));
  // A range with its period written after it is pay too ("£42,750 - £50,250 per year" on the line after the title, "€700 -
  // €1000 per week"), unless a not-pay word comes with it ("$1,000 - $2,000 per year for your training budget"): benefits
  // are single figures, rarely ranges (2026-10-06, the salaries yardstick's misses).
  // Nor a cost: "onsite accommodation if required at £26 - £43 per night (£370 - £470 per month)" (Pulse, 2026-10-06).
  const statedRange = isRange && statedAfter !== null && !NOT_PAY_BEFORE.test(afterUnit.slice(0, 50))
    && !COST_NEAR.test(before.slice(-80)) && !COST_NEAR.test(afterUnit.slice(0, 50));
  if (!hasPayWord && !(explicit === 'hour' || stated === 'day' || (explicit && inTitleLine) || statedRange)) return null;

  let period = explicit;
  if (!period) {
    // No period stated: a yearly figure or an hourly rate, judged by size.
    if (withinBounds(min, currency, 'year') && withinBounds(max, currency, 'year')) period = 'year';
    else if (withinBounds(max, currency, 'hour') && (USD_PER_UNIT[currency] ?? 0) * max <= 150) period = 'hour';
    // Where pay is quoted by the month, a month's worth with no period is a month's: "het salaris bedraagt € 3000-3750".
    else if (MONTHLY_PAY_CURRENCIES.has(currency) && hasPayWord && (USD_PER_UNIT[currency] ?? 0) * min >= 900
      && withinBounds(min, currency, 'month') && withinBounds(max, currency, 'month')) period = 'month';
    else return null;
  }
  // A yearly salary labelled "per week" ("$53,000 per week" for a pet groomer, as Jooble sends 1 in 80 of its salaries,
  // 2026-10-05): more than any week's pay, and a plausible year's, is a year's.
  if (period === 'week' && !withinBounds(min, currency, 'week') && withinBounds(min, currency, 'year') && withinBounds(max, currency, 'year')
      && (USD_PER_UNIT[currency] ?? 0) * min > PERIOD_BOUNDS.week[1]) period = 'year';
  if (!withinBounds(min, currency, period) || !withinBounds(max, currency, period)) return null;
  return { min: round(min), max: round(max), currency, period, index: start, isRange };
}

function round(amount: number): number {
  return amount >= 1000 ? Math.round(amount) : Math.round(amount * 100) / 100;
}

/** Text of a description with tags and common entities removed. */
export function plainText(html: string): string {
  return String(html ?? '')
    .replace(/<(?:br|\/p|\/div|\/li|\/h\d)\b[^>]*>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;|&#160;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&#36;|&dollar;/gi, '$')
    .replace(/&pound;|&#163;/gi, '£')
    .replace(/&euro;|&#8364;/gi, '€')
    .replace(/&ndash;|&#8211;/gi, '–')
    .replace(/&mdash;|&#8212;/gi, '—')
    .replace(/&[a-z]+;|&#\d+;/gi, ' ')
    // UTF-8 read as Latin-1 ("Â£58,092", "â‚¬"), as some feeds send it.
    .replace(/(?:Ã‚)?Â([£€ ])/g, '$1')
    .replace(/â‚¬/g, '€');
}

/**
 * The pay a posting's text states, or null. Ranges are preferred over single figures; overlapping
 * ranges in the same currency and period (pay zones: "CA: $150k-$200k; NY: $140k-$190k") merge, but a
 * separate one (on-target earnings after base pay) doesn't.
 */
// A period word glued to the next field by stripped markup: "$17.00 per hourJob title", "$35.71 / hourRemote", "$700-$900 /
// Weekly6:30am" (2026-10-06). Case-sensitive, so only a capital or a digit after it splits it.
const GLUED_PERIOD = /((?:\/\s?|\b[Pp]er\s+|\b[Aa]n?\s+)(?:[Hh]ours?|[Hh]rs?|[Dd]ay|[Ww]eek|[Mm]onth|[Yy]ear|[Yy]r|[Aa]nnum)|\b(?:[Hh]ourly|[Dd]aily|[Ww]eekly|[Mm]onthly|[Yy]early|[Aa]nnually))(?=[A-Z0-9])/g;

export function parseSalaryFromText(text: string, options: { location?: string } = {}): TextSalary | null {
  // "€ 2.700,- tot € 4.500,-": whole euros, as Dutch and German ads write them.
  const plain = plainText(text).replace(GLUED_PERIOD, '$1 ').replace(/(\d),[-–](?![\d-])/g, '$1');
  if (!/\d/.test(plain)) return null;
  const local = { dollar: dollarCurrencyForLocation(options.location), krone: kroneCurrencyForLocation(options.location) };
  const candidates: Candidate[] = [];
  const taken: Array<[number, number]> = [];
  for (const pattern of [SUFFIX_RANGE, MONEY]) {
    pattern.lastIndex = 0;
    for (const match of plain.matchAll(pattern)) {
      const start = match.index ?? 0;
      const end = start + match[0].length;
      if (taken.some(([from, to]) => start < to && end > from)) continue;
      const candidate = readCandidate(plain, match, local);
      if (!candidate) continue;
      taken.push([start, end]);
      candidates.push(candidate);
    }
  }
  if (candidates.length === 0) return null;
  candidates.sort((a, b) => Number(b.isRange) - Number(a.isRange) || a.index - b.index);
  const first = candidates[0];
  let { min, max } = first;
  for (const candidate of candidates.slice(1)) {
    if (!first.isRange || !candidate.isRange || candidate.currency !== first.currency || candidate.period !== first.period) continue;
    if (candidate.min > max || candidate.max < min) continue;
    if (Math.max(max, candidate.max) / Math.min(min, candidate.min) > 5) continue;
    min = Math.min(min, candidate.min);
    max = Math.max(max, candidate.max);
  }
  return { min, max, currency: first.currency, period: first.period };
}

/** A source's salary field as text ("$87k - $121k", "€40.000 - €50.000 a year"): no pay word needed. */
export function parseSalaryField(text: string, options: { location?: string } = {}): TextSalary | null {
  const value = String(text ?? '').trim();
  return value ? parseSalaryFromText(`Salary: ${value}`, options) : null;
}

/** The period a bare pay range most plausibly covers (a year, else a month, else an hour), or null. */
export function inferSalaryPeriod(min: number, max: number, currency: string): SalaryPeriod | null {
  for (const period of ['year', 'month', 'hour'] as const) {
    if (withinBounds(min, currency, period) && withinBounds(max, currency, period)) return period;
  }
  return null;
}

/** A structured pay range (amounts and a currency code), checked for plausibility; the period is inferred when missing. */
export function salaryFromRange(minValue: unknown, maxValue: unknown, currencyCode: unknown, period?: SalaryPeriod | readonly SalaryPeriod[] | null): TextSalary | null {
  const currency = String(currencyCode ?? '').trim().toUpperCase() || 'USD';
  let min = Number(minValue);
  let max = Number(maxValue);
  if (!Number.isFinite(min) || min <= 0) min = max;
  if (!Number.isFinite(max) || max <= 0) max = min;
  if (!Number.isFinite(min) || min <= 0) return null;
  if (min > max) [min, max] = [max, min];
  // A list is the periods to try, most likely first.
  if (Array.isArray(period)) {
    const fits = period.find((candidate) => withinBounds(min, currency, candidate) && withinBounds(max, currency, candidate));
    return fits ? { min: round(min), max: round(max), currency, period: fits } : null;
  }
  const single = period as SalaryPeriod | null | undefined;
  if (!USD_PER_UNIT[currency]) return single ? { min: round(min), max: round(max), currency, period: single } : null;
  const resolved = single ?? inferSalaryPeriod(min, max, currency);
  if (!resolved || !withinBounds(min, currency, resolved) || !withinBounds(max, currency, resolved)) return null;
  return { min: round(min), max: round(max), currency, period: resolved };
}

/**
 * A source's own pay checked for plausibility (2026-10-06 veracity audit). An amount that fits only a year is a year:
 * EdJoin's "$33,500 a week" for a teacher, "$241,200 a month" for an HR chief. One that fits no period is dropped (null).
 * A top more than 8 times the bottom, or too high for its period, is a slipped digit, so only the bottom is kept:
 * Reed's "£35,000 - £450,000" for a field service engineer. An amount below its period's floor that fits only an hour is
 * an hour: EdJoin's "$22 a year" for an intervention specialist, "$14 - $16.50 a week". Other amounts below a period's
 * floor are left alone (a coach's $3,000 season), and so is pay in a currency or period this can't judge.
 */
export function plausiblePostedPay(min: number | undefined, max: number | undefined, currencyCode: unknown, periodValue: unknown):
  { min?: number; max?: number; period?: SalaryPeriod } | null {
  const currency = String(currencyCode ?? '').trim().toUpperCase();
  const rate = USD_PER_UNIT[currency];
  const period = typeof periodValue === 'string' && periodValue in PERIOD_BOUNDS ? periodValue as SalaryPeriod : null;
  if (!rate || !period) return { min, max };
  const tooHigh = (amount: number | undefined, unit: SalaryPeriod) => amount !== undefined && amount * rate > PERIOD_BOUNDS[unit][1];
  let resolved = period;
  let high = max;
  if (tooHigh(min ?? max, period)) {
    if (period === 'year' || ![min, max].every((amount) => amount === undefined || withinBounds(amount, currency, 'year'))) return null;
    resolved = 'year';
  } else if (tooHigh(high, period)) {
    high = undefined;
  } else if (period !== 'hour' && [min, max].every((amount) => amount === undefined || onlyAnHour(amount, currency))) {
    resolved = 'hour';
  }
  if (min !== undefined && high !== undefined && high > 8 * min) high = undefined;
  return { min, max: high, period: resolved };
}

/** "hourly", "per year", "MONTH", "yearly" -> a period, or null. */
export function salaryPeriodFromLabel(label: unknown): SalaryPeriod | null {
  const text = String(label ?? '').toLowerCase();
  if (/hour|hr\b/.test(text)) return 'hour';
  if (/day|daily/.test(text)) return 'day';
  if (/week/.test(text)) return 'week';
  if (/month/.test(text)) return 'month';
  if (/year|annual|annum|yr\b/.test(text)) return 'year';
  return null;
}
