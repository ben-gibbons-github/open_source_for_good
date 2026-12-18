// `npm run build` checks the icon font subset (scripts/subset_icons.py) holds every icon the source names: a name in
// <Icon name="..."> or any quoted string or JSX text that is a Material Symbols name. A missing one would show as its name in
// letters, so the build stops and says to run the subsetter again.
import { readFileSync, readdirSync, statSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const client = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const kept = new Set(JSON.parse(readFileSync(path.join(client, 'src/assets/icons/icons.json'), 'utf8')))
const known = new Set(readFileSync(path.join(client, 'node_modules/material-symbols/index.d.ts'), 'utf8').match(/"[a-z0-9_]+"/g).map((s) => s.slice(1, -1)))
const files = []
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name)
    if (statSync(full).isDirectory()) walk(full)
    else if (/\.(tsx?|css)$/.test(name)) files.push(full)
  }
}
walk(path.join(client, 'src'))
files.push(path.join(client, 'index.html'))
const missing = new Map()
for (const file of files) {
  const text = readFileSync(file, 'utf8')
  const names = [
    ...[...text.matchAll(/<Icon[^>]*\bname=["']([a-z0-9_]+)["']/g)].map((m) => m[1]),
    ...[...text.matchAll(/['"`]([a-z0-9_]{2,40})['"`]|>\s*([a-z0-9_]{2,40})\s*</g)].map((m) => m[1] || m[2]).filter((name) => known.has(name)),
  ]
  for (const name of names) if (!kept.has(name)) missing.set(name, path.relative(client, file))
}
if (missing.size) {
  console.error(`Icons missing from the icon font subset: ${[...missing].map(([name, file]) => `${name} (${file})`).join(', ')}.`)
  console.error('Run: python3 client/scripts/subset_icons.py')
  process.exit(1)
}
console.log(`Icon font subset holds all ${kept.size} icons the source names.`)
