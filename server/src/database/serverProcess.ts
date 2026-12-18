// Imported first by index.ts: marks this process as the running server, whose connection may not write employer rows
// (employerWriteGuard.ts). The CLIs and tests don't import it, so they still write.
process.env.SERVER_EMPLOYERS_READ_ONLY = '1'
