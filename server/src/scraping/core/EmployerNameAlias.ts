import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ScrapedEmployer } from './ScrapedEmployer.js';

/**
 * The same company arrives under several spellings: "Chime Financial, Inc" and
 * "Chime Financial", "A.O. Smith Corp." and "A. O. Smith", "Ōura" and "Oura",
 * "X GmbH & Co. KG" and "X GmbH&Co.KG". Employer AI data is stored per exact
 * (lowercased) name, so each spelling used to be audited separately, a paid call
 * each time. canonicalEmployerName() folds case, accents, punctuation, a leading
 * "The", and trailing legal forms or "Careers"/"Jobs", so spellings of one company
 * share one AI record. It keeps word boundaries ("Penny Lane" isn't "Pennylane")
 * and ignores canonical names under 4 characters (acronyms like "AIM" or "ETS" are
 * too ambiguous), to avoid merging different companies.
 *
 * EMPLOYER_NAME_ALIASING=false turns it off.
 */
const LEGAL_FORM_WORDS = new Set([
  'inc', 'incorporated', 'llc', 'ltd', 'limited', 'plc', 'corp', 'corporation', 'co', 'company',
  'gmbh', 'mbh', 'ag', 'se', 'kg', 'kgaa', 'sa', 'sas', 'sarl', 'srl', 'spa', 'bv', 'nv',
  'oy', 'oyj', 'ab', 'pty', 'pte', 'lp', 'llp', 'pc', 'ug', 'sl', 'sau',
]);
const TRAILING_GENERIC_WORDS = new Set(['careers', 'jobs', 'hiring']);
const MIN_CANONICAL_LENGTH = 4;

export function isEmployerNameAliasingEnabled(): boolean {
  return !['0', 'false', 'off', 'no'].includes(String(process.env.EMPLOYER_NAME_ALIASING ?? '').trim().toLowerCase());
}

// Curated aliases (data/employer-aliases.txt; mirrored in python/ai_batch.py canonical_name): "alias = target" in folded form, and "keep: name" for a
// name the folding would wrongly merge with another organisation's (its leading "the" stays).
const aliasFile = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../data/employer-aliases.txt');
let curated: { alias: Map<string, string>; keep: Set<string> } | null = null;
function curatedAliases(): { alias: Map<string, string>; keep: Set<string> } {
  if (curated) return curated;
  const alias = new Map<string, string>();
  const keep = new Set<string>();
  if (existsSync(aliasFile)) {
    for (const raw of readFileSync(aliasFile, 'utf8').split('\n')) {
      const line = raw.replace(/#.*$/, '').trim();
      if (!line) continue;
      if (line.startsWith('keep:')) keep.add(line.slice(5).trim());
      else if (line.includes('=')) { const [a, b] = line.split('=').map((x) => x.trim()); if (a && b) alias.set(a, b); }
    }
  }
  curated = { alias, keep };
  return curated;
}

/** '' when the name is too short (or not Latin script) to alias safely. */
export function canonicalEmployerName(name: unknown): string {
  const words = String(name ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
    .split(' ')
    .filter(Boolean);

  const { alias, keep } = curatedAliases();
  const keptApart = keep.has(words.join(' '));
  if (words.length > 1 && words[0] === 'the' && !keptApart) {
    words.shift();
  }
  while (words.length > 1) {
    const last = words[words.length - 1];
    if (LEGAL_FORM_WORDS.has(last) || TRAILING_GENERIC_WORDS.has(last)) {
      words.pop();
    } else if (last === 'and' && words.length > 2 && LEGAL_FORM_WORDS.has(words[words.length - 2])) {
      // "GmbH & Co. KG" -> "gmbh and co kg": drop the "and" joining two legal forms.
      words.pop();
    } else {
      break;
    }
  }

  const folded = words.join(' ');
  const canonical = alias.get(folded) ?? folded;
  return canonical.length >= MIN_CANONICAL_LENGTH ? canonical : '';
}

export type EmployerSummaryField = 'ai_summary' | 'ai_red_flag_summary' | 'ai_impact_summary' | 'employeeQualityOfLifeSummary';

/** Trimmed length of each AI summary, for records that carry scores but not the texts. */
export type EmployerSummaryLengths = Record<EmployerSummaryField, number>;

// Search ranks jobs with score-only employer records (ScrapedEmployerCache.getEmployerScoresByName):
// their summaries are left empty, so what the texts would say about "has data" is kept here.
const summaryLengthsByEmployer = new WeakMap<ScrapedEmployer, EmployerSummaryLengths>();

export function setEmployerSummaryLengths(employer: ScrapedEmployer, lengths: EmployerSummaryLengths): void {
  summaryLengthsByEmployer.set(employer, lengths);
}

/** Summary lengths recorded for a score-only record, or undefined for a record with its texts. */
export function getEmployerSummaryLengths(employer: ScrapedEmployer): EmployerSummaryLengths | undefined {
  return summaryLengthsByEmployer.get(employer);
}

/** Whether the employer has this AI summary (score-only records answer from their recorded lengths). */
export function employerHasSummary(employer: ScrapedEmployer, field: EmployerSummaryField): boolean {
  const lengths = summaryLengthsByEmployer.get(employer);
  return lengths ? lengths[field] > 0 : String(employer[field] ?? '').trim().length > 0;
}

function hasAuditData(employer: ScrapedEmployer): boolean {
  return Number(employer.ai_score) > 0
    || Number(employer.ai_red_flag_score) > 0
    || employerHasSummary(employer, 'ai_summary')
    || employerHasSummary(employer, 'ai_red_flag_summary');
}

function hasImpactData(employer: ScrapedEmployer): boolean {
  return Number(employer.ai_impact_score) > 0 || employerHasSummary(employer, 'ai_impact_summary');
}

function hasQualityOfLifeData(employer: ScrapedEmployer): boolean {
  return Number(employer.employeeQualityOfLifeScore) > 0
    || employerHasSummary(employer, 'employeeQualityOfLifeSummary');
}

export function employerHasAnyAiData(employer: ScrapedEmployer | null | undefined): boolean {
  return Boolean(employer) && (hasAuditData(employer!) || hasImpactData(employer!) || hasQualityOfLifeData(employer!));
}

function aliasRank(employer: ScrapedEmployer): number {
  const sections = Number(hasAuditData(employer)) + Number(hasImpactData(employer)) + Number(hasQualityOfLifeData(employer));
  const promptVersion = Number.parseFloat(String(employer.promptVersion ?? '')) || 0;
  return sections * 1000 + promptVersion;
}

/** Which of two spellings' records the group should share: the more complete, then newer-prompt one. */
export function isBetterAliasEmployer(candidate: ScrapedEmployer, current: ScrapedEmployer): boolean {
  return aliasRank(candidate) > aliasRank(current);
}
