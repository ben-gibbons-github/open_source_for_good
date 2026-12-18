import { listRedFlagEmployers, RED_FLAG_RULES } from './RedFlagHiding.js'

// The employers the live site hides for serious red flags (RedFlagHiding.ts), and why. Reads the stored scorecards.
//   npm run redFlags

const flagged = listRedFlagEmployers()
console.log(`Hidden on the live site (NODE_ENV=production): ${flagged.length} employer(s) with a scorecard showing one of`)
console.log(RED_FLAG_RULES.map(([, key, levels]) => `  ${key}: ${levels.join(' or ')}`).join('\n'))
console.log('')
for (const { employer, reasons } of flagged) console.log(`  ${employer}: ${reasons.join('; ')}`)
