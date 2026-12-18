import type { DatabaseSync } from 'node:sqlite';
import { getCacheDb } from '../../../database/connection.js';

// What we know about an employer beyond its name, for the employer AI prompt: its own website and a
// short excerpt of how its job pages describe it (EmployerAbout.ts). Filled by the page checks from the
// job pages' structured data, and from the ATS boards that name the employer's website (Ashby). Keyed
// like the employer AI records: the company name, trimmed and lowercased.

export interface EmployerContext {
  website: string;
  about: string;
  /** The name the job page's structured data gives (hiringOrganization.name). */
  organizationName: string;
  /** Where it was read. */
  sourceUrl: string;
  updatedAtMs: number;
}

let tableReady = false;

function db(): DatabaseSync {
  const database = getCacheDb();
  if (!tableReady) {
    database.exec(`
      CREATE TABLE IF NOT EXISTS employer_context (
        employer_key TEXT PRIMARY KEY,
        website TEXT NOT NULL DEFAULT '',
        about TEXT NOT NULL DEFAULT '',
        organization_name TEXT NOT NULL DEFAULT '',
        source_url TEXT NOT NULL DEFAULT '',
        updated_at_ms INTEGER NOT NULL
      );
    `);
    tableReady = true;
  }
  return database;
}

export function employerContextKey(companyName: unknown): string {
  return String(companyName ?? '').trim().toLowerCase();
}

export function getEmployerContext(companyName: unknown): EmployerContext | null {
  const key = employerContextKey(companyName);
  if (!key) return null;
  const row = db().prepare('SELECT * FROM employer_context WHERE employer_key = ?').get(key) as
    | { website: string; about: string; organization_name: string; source_url: string; updated_at_ms: number }
    | undefined;
  return row
    ? { website: row.website, about: row.about, organizationName: row.organization_name, sourceUrl: row.source_url, updatedAtMs: Number(row.updated_at_ms) }
    : null;
}

/** Records what a page says about an employer; a field left empty keeps what an earlier reading found. */
export function recordEmployerContext(companyName: unknown, context: Partial<Omit<EmployerContext, 'updatedAtMs'>>, nowMs = Date.now()): void {
  const key = employerContextKey(companyName);
  const website = String(context.website ?? '').trim();
  const about = String(context.about ?? '').trim();
  const organizationName = String(context.organizationName ?? '').trim();
  if (!key || (!website && !about && !organizationName)) return;
  db().prepare(`
    INSERT INTO employer_context (employer_key, website, about, organization_name, source_url, updated_at_ms)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(employer_key) DO UPDATE SET
      website = CASE WHEN excluded.website != '' THEN excluded.website ELSE employer_context.website END,
      about = CASE WHEN excluded.about != '' THEN excluded.about ELSE employer_context.about END,
      organization_name = CASE WHEN excluded.organization_name != '' THEN excluded.organization_name ELSE employer_context.organization_name END,
      source_url = excluded.source_url,
      updated_at_ms = excluded.updated_at_ms
  `).run(key, website, about, organizationName, String(context.sourceUrl ?? ''), nowMs);
}
