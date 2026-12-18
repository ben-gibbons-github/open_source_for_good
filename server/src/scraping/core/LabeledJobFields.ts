import { metaKey, metaPairs, seniorityPairs, type JobMetaTag } from './JobMetaTags.js';
import { parseSalaryField, type TextSalary } from './SalaryText.js';

// Career sites that show a posting as label/value pairs ("Position Type: Regular Full-Time", "Min:
// USD $19.00/Hr.", "Career Level: Entry-Level"): the pairs as meta tags under the shared keys where
// the label means one of them, and the pay they state.

export interface LabeledField {
  label: string;
  value: string;
}

// Where the job is, when it was posted and how it's filed: kept elsewhere or not about the job.
const SKIPPED = /^(?:id|job id|job #|job number|req(?:uisition)?\.?\s*(?:id|#|no\.?|number)?|reference(?: (?:no\.?|number|code))?|ref(?:\.|erence)?(?: (?:no\.?|number))?|posting id|posted(?: date| on)?|date posted|post date|posting date|open date|closing date|close date|expiration date|apply by|^area$|^region$|.*\b(?:locations?|address|city|state|zip|postal code|country|province|county|url|website)\b(?!\s*type).*|.*posted date.*|.*external company.*|.*\b(?:phone|e-?mail|fax|contact|recruiter|hiring manager|line number)\b.*|(?:updated|created|modified|last modified|expiration|closing) date|^date$|^name$|.*\b(?:ciudad|estado|provincia|país|pais|ville|stadt|solicitud)\b.*)$/i;

const SALARY_LABEL = /salary|pay\b|pay range|wage|compensation|hourly rate|rate of pay|^min(?:imum)?\b|^max(?:imum)?\b|\bmin(?:imum)?\s+(?:pay|rate|salary|wage)|\bmax(?:imum)?\s+(?:pay|rate|salary|wage)/i;

const KEYED_LABELS: Array<[RegExp, string]> = [
  [/location type|work(?:place)?\s*(?:type|arrangement|model|setting|mode)|^remote|remote (?:status|eligible|option)/i, 'workplace_type'],
  [/employment type|position type|job type|^type$|time type|worker type|employee type|employment status|position status|full[\s/-]?time|part[\s/-]?time/i, 'employment_type'],
  [/shift/i, 'shift'],
  [/schedule|work hours|hours|workdays|work days/i, 'schedule'],
  [/department|dept\.?\b|division|^team$/i, 'department'],
  [/category|job family|function|area of interest|discipline|specialty|specialization|job field|field of work|profession/i, 'category'],
  [/education|degree/i, 'education'],
  [/experience/i, 'experience_required'],
  [/clearance/i, 'clearance'],
  [/industry|sector|line of business/i, 'industry'],
  [/travel/i, 'travel'],
  [/union/i, 'union'],
  [/contract|duration|term\b/i, 'contract_type'],
];

function readSalary(fields: LabeledField[], location?: string): TextSalary | null {
  const payFields = fields.filter((field) => SALARY_LABEL.test(field.label));
  const low = payFields.find((field) => /\bmin/i.test(field.label));
  const high = payFields.find((field) => /\bmax/i.test(field.label));
  if (low || high) {
    const min = low ? parseSalaryField(low.value, { location }) : null;
    const max = high ? parseSalaryField(high.value, { location }) : null;
    if (min && max && min.currency === max.currency && min.period === max.period) {
      return { ...min, min: Math.min(min.min, max.min), max: Math.max(min.max, max.max) };
    }
    if (min || max) return min ?? max;
  }
  for (const field of payFields) {
    const parsed = parseSalaryField(field.value, { location });
    if (parsed) return parsed;
  }
  return null;
}

/** Meta tags and stated pay from a posting's label/value pairs. */
export function readLabeledJobFields(fields: LabeledField[], options: { location?: string } = {}): { meta: JobMetaTag[]; salary: TextSalary | null } {
  const meta: JobMetaTag[] = [];
  for (const { label: rawLabel, value: rawValue } of fields) {
    const label = String(rawLabel ?? '').replace(/[:*]+\s*$/g, '').replace(/\s+/g, ' ').trim();
    const value = String(rawValue ?? '').replace(/\s+/g, ' ').trim();
    if (!label || !value || SALARY_LABEL.test(label) || SKIPPED.test(label)) continue;
    if (/career level|experience level|seniority|job level|position level|level of experience/i.test(label)) {
      meta.push(...seniorityPairs(value));
      continue;
    }
    const key = KEYED_LABELS.find(([pattern]) => pattern.test(label))?.[1];
    if (key === 'workplace_type' && /^(?:yes|true|y)$/i.test(value)) meta.push(['workplace_type', 'remote']);
    else if (key === 'workplace_type' && /^(?:no|false|n)$/i.test(value)) continue;
    else if (key) meta.push(...metaPairs(key, value.split(/\s*[;|]\s*/)));
    else meta.push(...metaPairs(metaKey(label), value));
  }
  return { meta, salary: readSalary(fields, options.location) };
}
