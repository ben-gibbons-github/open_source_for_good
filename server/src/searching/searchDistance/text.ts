export function toSafeText(value: unknown): string {
  if (value === null || value === undefined) {
    return ''
  }
  return String(value).toLowerCase()
}

// Country detection checks hundreds of aliases per location; compile each alias's pattern once.
const aliasPatterns = new Map<string, RegExp>()

export function containsAlias(text: string, alias: string): boolean {
  let pattern = aliasPatterns.get(alias)
  if (pattern === undefined) {
    const escapedAlias = alias.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    pattern = new RegExp(`(^|[^a-z])${escapedAlias}([^a-z]|$)`, 'i')
    aliasPatterns.set(alias, pattern)
  }
  return pattern.test(text)
}
