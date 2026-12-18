// A job's metadata tags: plain strings ("visa sponsorship") or [key, value] pairs
// (["seniority", "senior"], ["skill", "python"]). Keys repeat for lists (one pair per skill). Every
// source tags differently; these keys mean the same thing everywhere:
//   seniority        intern | entry | mid | senior | lead | manager | director | executive
//   experience_years "3+", "3-5"
//   employment_type, sector, industry, org_size, department, category, education, skill
// A value worked out rather than given by the source says where it came from:
// ["seniority_from", "title"], ["experience_years_from", "description"].

export type JobMetaTag = string | [string, string];

export const MAX_JOB_META_TAGS = 100;
const MAX_KEY_LENGTH = 40;
const MAX_VALUE_LENGTH = 80;

export const SENIORITY_LEVELS = ['intern', 'entry', 'mid', 'senior', 'lead', 'manager', 'director', 'executive'] as const;
export type SeniorityLevel = typeof SENIORITY_LEVELS[number];

// Kept first when a job has more tags than the cap: the keys filtering and scoring will use.
const SHARED_KEYS = [
  'seniority', 'seniority_from', 'experience_years', 'experience_years_from', 'employment_type', 'sector', 'industry',
  'org_size', 'department', 'category', 'education',
];
const SHARED_KEY_RANK = new Map(SHARED_KEYS.map((key, index) => [key, index]));

function cleanText(value: unknown, maxLength: number): string {
  return String(value ?? '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, maxLength)
    .trim();
}

export function metaKey(key: unknown): string {
  return cleanText(key, 200)
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, MAX_KEY_LENGTH);
}

function tagRank(tag: JobMetaTag): number {
  if (typeof tag === 'string') return SHARED_KEYS.length + 1;
  if (tag[0] === 'skill') return SHARED_KEYS.length;
  return SHARED_KEY_RANK.get(tag[0]) ?? SHARED_KEYS.length + 1;
}

/**
 * Tags cleaned (keys snake_case, text trimmed to 80 characters, empties and repeats dropped) and
 * capped at 100: shared keys first, then skills, then the source's own tags.
 */
export function normalizeJobMetaTags(tags: unknown): JobMetaTag[] {
  if (!Array.isArray(tags)) return [];
  const seen = new Set<string>();
  const cleaned: Array<{ tag: JobMetaTag; order: number }> = [];
  for (const raw of tags) {
    let tag: JobMetaTag | null = null;
    if (Array.isArray(raw)) {
      const key = metaKey(raw[0]);
      const value = cleanText(raw[1], MAX_VALUE_LENGTH);
      if (key && value) tag = [key, value];
    } else if (typeof raw === 'string' || typeof raw === 'number') {
      const value = cleanText(raw, MAX_VALUE_LENGTH);
      if (value) tag = value;
    }
    if (!tag) continue;
    const dedupeKey = typeof tag === 'string' ? `\u0001${tag.toLowerCase()}` : `${tag[0]}\u0000${tag[1].toLowerCase()}`;
    if (seen.has(dedupeKey)) continue;
    seen.add(dedupeKey);
    cleaned.push({ tag, order: cleaned.length });
    // Enough to fill the cap even if everything later ranks higher.
    if (cleaned.length >= MAX_JOB_META_TAGS * 5) break;
  }
  return cleaned
    .sort((a, b) => tagRank(a.tag) - tagRank(b.tag) || a.order - b.order)
    .slice(0, MAX_JOB_META_TAGS)
    .map((entry) => entry.tag);
}

/** The first value of a key, or undefined. */
export function metaValue(tags: readonly JobMetaTag[] | undefined, key: string): string | undefined {
  for (const tag of tags ?? []) {
    if (Array.isArray(tag) && tag[0] === key) return tag[1];
  }
  return undefined;
}

/** Pairs for a list of values under one key, skipping empties: metaPairs('skill', ['SQL', '']). */
export function metaPairs(key: string, values: unknown): Array<[string, string]> {
  const list = Array.isArray(values) ? values : [values];
  return list.map((value) => cleanText(value, MAX_VALUE_LENGTH)).filter(Boolean).map((value) => [key, value]);
}

// Titles that name the job, not a level: a case manager or product manager manages no one.
const NOT_PEOPLE_MANAGER = /\b(?:case|care|account|accounts|product|project|program|programme|property|community|social media|content|relationship|territory|brand|category|release|asset|portfolio|client|claims?|utilization|campaign|channel|partner|vendor|facilities|office|events?|marketing)\s+manager/i;

const TITLE_LEVELS: Array<[SeniorityLevel, RegExp]> = [
  // Officer acronyms count only as the title itself ("CFO", "CEO - Acme"), not "Personal Assistant, CEO".
  ['executive', /\b(?:chief\s+[\w-]+\s+officer|chief executive|president|vice[-\s]president|svp|evp|avp|managing director|geschäftsführer\w*|directeur général|director general|superintendent of schools)\b|^\s*(?:ceo|cfo|coo|cto|cio|cmo|chro|ciso|vp)\b/i],
  // A school principal runs the school; a "Principal Engineer" is a senior individual contributor.
  ['director', /\b(?:director|directrice|directeur|direktor\w*|head of|leiter(?:in)? der|abteilungsleiter\w*|bereichsleiter\w*|(?:school|elementary|middle|high|charter|academy|assistant|vice)\s+principal)\b|^\s*principal\s*(?:[-–,:(|/]|$|of\b|at\b)/i],
  ['manager', /\b(?:manager|managerin|supervisor|superintendent|foreman|forewoman|leiter(?:in)?|teamleiter\w*|gerente|responsable|chef d'équipe|chef de service|jefe|jefa)\b/i],
  ['lead', /\b(?:lead|principal|staff\s+(?:engineer|software|data|scientist|product|designer|machine|ml|security|backend|frontend)|charge nurse)\b/i],
  ['senior', /\b(?:senior|sr\.?|snr|expert|experienced|confirmé|confirmée)\b/i],
  ['intern', /\b(?:intern|interns|internship|co-?op|werkstudent\w*|praktikant\w*|praktikum|stagiaire|stagiair|becari[oa]|prácticas|summer student|apprentice|apprenticeship|auszubildende\w*|ausbildung|azubi|alternance|alternant\w*)\b/i],
  ['entry', /\b(?:junior|jr\.?|entry[-\s]level|graduate|new grad|associate|trainee|débutant\w*|berufseinsteiger\w*|einsteiger\w*)\b/i],
];

// A grade after the title: "Engineer II", "Nurse III - Nights".
const TITLE_GRADE = /\s(I|II|III|IV|V)(?=\s*(?:[-,(/|–]|$))/;
const GRADE_LEVELS: Record<string, SeniorityLevel> = { I: 'entry', II: 'mid', III: 'senior', IV: 'senior', V: 'senior' };

/** The level a title names ("Senior Nurse" -> senior, "Head of Sales" -> director), or null. */
export function seniorityFromTitle(title: string): SeniorityLevel | null {
  const text = String(title ?? '');
  if (!text.trim()) return null;
  for (const [level, pattern] of TITLE_LEVELS) {
    if (level === 'manager' && NOT_PEOPLE_MANAGER.test(text) && !/\b(?:senior manager|general manager|store manager|branch manager|team manager)\b/i.test(text)) continue;
    // A grade outranks training words but not a stated level ("Senior Engineer II" is senior).
    if (level === 'intern') {
      const grade = text.match(TITLE_GRADE)?.[1];
      if (grade) return GRADE_LEVELS[grade];
    }
    // "Associate" is entry level in a sales or warehouse title, not in an academic or legal rank.
    if (level === 'entry' && /\bassociate\s+(?:professor|dean|general counsel|partner)\b/i.test(text)) return 'senior';
    // A faculty post isn't entry level whatever its rank word says ("Faculty Nurse Anesthesia Associate"), unless the title
    // also says it is ("Junior Faculty Trainee").
    if (level === 'entry' && /\bfaculty\b/i.test(text) && !/\b(?:junior|jr\.?|entry[-\s]level|new grad|trainee)\b/i.test(text)) continue;
    if (pattern.test(text)) return level;
  }
  return null;
}

const EXPERIENCE = [
  // "3+ years of experience", "3-5 years' relevant experience", "minimum of 2 years experience"
  /(?<min>\d{1,2})\s*(?<plus>\+|plus)?\s*(?:(?:-|–|to)\s*(?<max>\d{1,2})\s*\+?\s*)?years?[’']?\s*(?:of\s+)?(?:[\w-]+\s+){0,4}?(?:experience|exp\b)/i,
  // "mindestens 3 Jahre Berufserfahrung", "3-5 Jahre Erfahrung"
  /(?<min>\d{1,2})\s*(?<plus>\+)?\s*(?:(?:-|–|bis)\s*(?<max>\d{1,2})\s*)?jahre?n?\s+(?:[\wäöü-]+\s+){0,3}?(?:berufserfahrung|erfahrung)/i,
  // "3 ans d'expérience", "2 à 5 ans d'expérience"
  /(?<min>\d{1,2})\s*(?<plus>\+)?\s*(?:(?:-|–|à)\s*(?<max>\d{1,2})\s*)?ans?\s+(?:minimum\s+)?d[’']expérience/i,
];

/** Years of experience a description asks for ("3+", "3-5"), or null. */
export function experienceYearsFromText(text: string): string | null {
  const plain = String(text ?? '').replace(/<[^>]+>/g, ' ');
  for (const pattern of EXPERIENCE) {
    const match = plain.match(pattern);
    if (!match?.groups) continue;
    const min = Number(match.groups.min);
    const max = match.groups.max ? Number(match.groups.max) : null;
    if (!Number.isFinite(min) || min > 30) continue;
    if (max !== null && (max <= min || max > 40)) continue;
    return max !== null ? `${min}-${max}` : `${min}+`;
  }
  return null;
}

const LABEL_LEVELS: Array<[SeniorityLevel, RegExp]> = [
  ['intern', /\b(?:intern|internship|student|apprentice|trainee|working student)/i],
  ['executive', /\b(?:executive|c[-\s]?level|c[-\s]?suite|vp|vice president|chief)/i],
  ['director', /\b(?:director|head)/i],
  ['manager', /\bmanag/i],
  ['lead', /\b(?:lead|principal|staff)/i],
  ['mid', /\b(?:mid|intermediate|middle)/i],
  ['senior', /\b(?:senior|experienced|expert)/i],
  ['entry', /\b(?:entry|junior|graduate|associate|beginner|no experience)/i],
];

/** A source's own level label ("Mid-Senior Level", "entry_level", "Director") on the shared scale, or null. */
export function seniorityFromLabel(label: unknown): SeniorityLevel | null {
  const text = String(label ?? '').replace(/_/g, ' ');
  if (!text.trim() || /not applicable|n\/a/i.test(text)) return null;
  return LABEL_LEVELS.find(([, pattern]) => pattern.test(text))?.[0] ?? null;
}

/** [seniority, level] from a source label plus the label itself, so nothing is lost in mapping. */
export function seniorityPairs(label: unknown): Array<[string, string]> {
  const level = seniorityFromLabel(label);
  return [...(level ? metaPairs('seniority', level) : []), ...metaPairs('experience_level', String(label ?? '').replace(/_/g, ' '))];
}
