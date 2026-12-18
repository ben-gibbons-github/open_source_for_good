import type { ScrapedEmployer } from './ScrapedEmployer.js';

// The oldest company-AI prompt whose answers the site uses (COMPANY_AI_MIN_PROMPT_VERSION in server/.env; 8.0 unless set).
// An employer whose AI answers come from an older prompt (7.0 and before: no citations, another score scale) is treated
// as not scored yet: no scores, summaries or ranking credit, and background AI queues it for the current prompt, whose
// answer then overwrites the old one. Nothing is deleted: set the minimum back to 7.0 and the older answers show again
// until they're overwritten.
const DEFAULT_MIN_PROMPT_VERSION = '8.0';

export function promptVersionNumber(version: unknown): number {
  const parsed = Number.parseFloat(String(version ?? '').trim());
  // Records from before prompt versions were kept count as 1.0.
  return Number.isFinite(parsed) ? parsed : 1;
}

export function minimumCompanyAiPromptVersion(): number {
  const configured = String(process.env.COMPANY_AI_MIN_PROMPT_VERSION ?? '').trim();
  const parsed = Number.parseFloat(configured || DEFAULT_MIN_PROMPT_VERSION);
  return Number.isFinite(parsed) ? parsed : Number.parseFloat(DEFAULT_MIN_PROMPT_VERSION);
}

/** Whether an employer's AI answers come from a prompt the site still uses (see above). */
export function meetsMinimumPromptVersion(employer: Pick<ScrapedEmployer, 'promptVersion'> | null | undefined): boolean {
  return Boolean(employer) && promptVersionNumber(employer!.promptVersion) >= minimumCompanyAiPromptVersion();
}
