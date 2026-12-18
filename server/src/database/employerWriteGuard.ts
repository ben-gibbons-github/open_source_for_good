import type { DatabaseSync } from 'node:sqlite'

/**
 * The running server never records to the employer database (the owner, 2026-11-02: "The server should never be able to
 * record to the employer database"). Employer rows (scraped_employer_cache: the AI summaries, scores, scorecards, versions,
 * classifications, legal checks) are written only by the Python pipeline and the CLIs (`npm run scoring-versions -- apply`);
 * the server process only reads them.
 *
 * index.ts sets SERVER_EMPLOYERS_READ_ONLY=1 through database/serverProcess.ts before anything opens the database; the CLIs
 * and tests don't, so they still write. In a flagged process getCacheDb() wraps the connection with this guard: a statement
 * that inserts into, updates, replaces in or deletes from scraped_employer_cache does nothing (run() reports 0 changes) and is
 * counted and logged once per statement shape, and exec() of such a statement throws. Schema changes (adding a column,
 * creating an index) are not records and pass.
 */
const EMPLOYER_WRITE = /\b(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+"?scraped_employer_cache"?\b/i

export function isEmployerWrite(sql: string): boolean {
  return EMPLOYER_WRITE.test(sql)
}

export function employersReadOnly(): boolean {
  return process.env.SERVER_EMPLOYERS_READ_ONLY === '1'
}

const refused = new Map<string, number>()

/** The employer writes the guard turned into no-ops, by statement shape (for tests and the start-up report). */
export function refusedEmployerWrites(): Array<{ sql: string; count: number }> {
  return [...refused.entries()].map(([sql, count]) => ({ sql, count }))
}

export function resetRefusedEmployerWritesForTesting(): void {
  refused.clear()
}

function noteRefused(sql: string): void {
  const shape = sql.replace(/\s+/g, ' ').trim().slice(0, 140)
  const count = (refused.get(shape) ?? 0) + 1
  refused.set(shape, count)
  if (count === 1) console.warn(`[EmployerWriteGuard] The server does not record to the employer database; refused: ${shape}`)
}

/** Wraps a connection so employer writes are refused (see the file comment). */
export function guardEmployerWrites<T extends Pick<DatabaseSync, 'prepare' | 'exec'>>(db: T): T {
  const prepare = db.prepare.bind(db)
  const exec = db.exec.bind(db)
  db.prepare = ((sql: string) => {
    const statement = prepare(sql)
    if (!isEmployerWrite(sql)) return statement
    return new Proxy(statement, {
      get(target, prop) {
        if (prop === 'run') {
          return () => {
            noteRefused(sql)
            return { changes: 0, lastInsertRowid: 0 }
          }
        }
        const value = Reflect.get(target, prop, target)
        return typeof value === 'function' ? value.bind(target) : value
      },
    })
  }) as T['prepare']
  db.exec = ((sql: string) => {
    if (isEmployerWrite(sql)) {
      noteRefused(sql)
      throw new Error('The server does not record to the employer database (EmployerWriteGuard).')
    }
    return exec(sql)
  }) as T['exec']
  return db
}
