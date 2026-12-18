import { metaPairs, type JobMetaTag } from './JobMetaTags.js';
import { parseSalaryField, salaryFromRange, salaryPeriodFromLabel, type TextSalary } from './SalaryText.js';

// schema.org JobPosting data (JSON-LD on career pages, Teamtailor's feed): its pay and the fields
// that describe the job.

type Loose = Record<string, unknown> | null | undefined;

function list(value: unknown): unknown[] {
  if (value === null || value === undefined || value === '') return [];
  return Array.isArray(value) ? value : [value];
}

function text(value: unknown): string {
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    return text(record.name ?? record.credentialCategory ?? record.description ?? '');
  }
  return '';
}

/** baseSalary: { currency, value: { minValue, maxValue | value, unitText } }. */
export function schemaOrgSalary(baseSalary: unknown): TextSalary | null {
  const salary = (Array.isArray(baseSalary) ? baseSalary[0] : baseSalary) as Loose;
  if (!salary || typeof salary !== 'object') return null;
  const value = salary.value as Loose | number | string;
  const amount = value && typeof value === 'object' ? value : { value };
  const min = amount.minValue ?? amount.value;
  const max = amount.maxValue ?? amount.value;
  const unit = (value && typeof value === 'object' ? value.unitText : undefined) ?? salary.unitText;
  const period = salaryPeriodFromLabel(unit);
  // Some sites put the pay text in the value: "£32,597-£35,412", "£54,732 - £63,105 Annually (FTE)".
  if (typeof min === 'string' && !Number.isFinite(Number(min))) {
    const parsed = parseSalaryField(`${min}${period && !salaryPeriodFromLabel(min) ? ` per ${period}` : ''}`);
    return parsed && (!salary.currency || parsed.currency === String(salary.currency).toUpperCase()) ? parsed : null;
  }
  return salaryFromRange(min, max, salary.currency, period);
}

/** Months of experience as years ("24" -> "2+"), or the requirement's text. */
function experience(value: unknown): string {
  const record = value && typeof value === 'object' ? value as Record<string, unknown> : null;
  const months = Number(record?.monthsOfExperience);
  if (Number.isFinite(months) && months > 0) return `${Math.round(months / 12)}+`;
  return text(value);
}

export function schemaOrgMeta(posting: Loose): JobMetaTag[] {
  if (!posting) return [];
  const years = list(posting.experienceRequirements).map(experience).find((value) => /^\d+\+$/.test(value));
  return [
    ...metaPairs('employment_type', list(posting.employmentType).map((type) => text(type).replace(/_/g, '-').toLowerCase())),
    ...metaPairs('industry', list(posting.industry).map(text)),
    ...metaPairs('category', list(posting.occupationalCategory).map(text)),
    ...(years ? metaPairs('experience_years', years) : metaPairs('experience_required', list(posting.experienceRequirements).map(experience))),
    ...metaPairs('education', list(posting.educationRequirements).map(text)),
    ...metaPairs('skill', list(posting.skills).flatMap((skill) => text(skill).split(/\s*[,;]\s*/)).slice(0, 30)),
    ...(/telecommute/i.test(text(posting.jobLocationType)) ? metaPairs('workplace_type', 'remote') : []),
  ];
}
