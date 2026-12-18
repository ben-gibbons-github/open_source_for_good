// Dark mode for the whole client (a visitor's ask, 2026-10-08: "a dark gray that fits the green you are using ... make the
// text a light gray instead of white"). The stylesheets stay written for the light theme; each one gets, as Vite loads it,
// a dark counterpart of every rule that sets a colour: the same selectors under :root[data-theme='dark'], with each colour
// worked out from the light one by the part it plays there, by fixed rules (darkColor below):
//
//   background  near-white surfaces become dark grays tinted with the site's green, lightest for cards (white) and
//               darker for the page (--bg); lighter tints and grays become lighter dark grays (further from white, further
//               from the page), keeping their hue when they have one (a red alert stays red); accent fills keep their hue
//               and stay mid-dark, so white text on them still reads
//   text        dark text becomes light gray (the darkest ink the lightest, never white), coloured text keeps its hue at a
//               lightness that reads on the dark surfaces; light text (on accent fills) stays light, at most light gray
//   border      light lines become lines a little lighter than the surfaces; coloured ones keep their hue
//   shadow      dark shadows become black and stronger (a soft shadow doesn't show on dark gray); light rings are borders
//
// A colour token (--primary, --ink ...) gets one dark value per part (--primary-text, --primary-bg ...), and the dark rules
// read the one for the part they set: teal text is light teal, a teal button stays teal. Every colour declaration gets its
// dark twin, even one with no colour in it ("background: transparent"), so the dark rules outrank each other exactly as
// the light ones do. Colours set in components' style attributes don't reach here: set them through a CSS variable.
//
//   node client/scripts/darkTheme.ts [file.css ...]   # prints each colour's dark value by part, to check the rules
import postcss, { type AtRule, type ChildNode, type Declaration, type Node, type Root, type Rule } from 'postcss'
import type { Plugin } from 'vite'

export const DARK = ":root[data-theme='dark']"

type Part = 'text' | 'background' | 'border' | 'shadow' | 'accent'
interface Rgba { r: number; g: number; b: number; a: number }
interface Lch { l: number; c: number; h: number; a: number }

// ── Colour maths (OKLab / OKLCH, Björn Ottosson) ──────────────────────────────────────────────────────────────────────
const toLinear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
const fromLinear = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055)

function toLch({ r, g, b, a }: Rgba): Lch {
  const [lr, lg, lb] = [r, g, b].map((v) => toLinear(v / 255))
  const l = Math.cbrt(0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb)
  const m = Math.cbrt(0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb)
  const s = Math.cbrt(0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb)
  const L = 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s
  const A = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s
  const B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s
  return { l: L, c: Math.hypot(A, B), h: ((Math.atan2(B, A) * 180) / Math.PI + 360) % 360, a }
}

function lchToLinear({ l, c, h }: Lch): [number, number, number] {
  const A = c * Math.cos((h * Math.PI) / 180)
  const B = c * Math.sin((h * Math.PI) / 180)
  const l_ = (l + 0.3963377774 * A + 0.2158037573 * B) ** 3
  const m_ = (l - 0.1055613458 * A - 0.0638541728 * B) ** 3
  const s_ = (l - 0.0894841775 * A - 1.291485548 * B) ** 3
  return [
    4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
    -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
    -0.0041960863 * l_ - 0.7034186147 * m_ + 1.707614701 * s_,
  ]
}

/** The sRGB colour, its chroma lowered until it fits (hue and lightness kept). */
function fromLch(lch: Lch): Rgba {
  let { c } = lch
  const inGamut = (rgb: number[]) => rgb.every((v) => v >= -0.0005 && v <= 1.0005)
  if (!inGamut(lchToLinear({ ...lch, c }))) {
    let lo = 0
    let hi = c
    for (let step = 0; step < 24; step += 1) {
      const mid = (lo + hi) / 2
      if (inGamut(lchToLinear({ ...lch, c: mid }))) lo = mid
      else hi = mid
    }
    c = lo
  }
  const [r, g, b] = lchToLinear({ ...lch, c }).map((v) => Math.round(fromLinear(Math.min(1, Math.max(0, v))) * 255))
  return { r, g, b, a: lch.a }
}

const NAMED: Record<string, string> = { white: '#ffffff', black: '#000000' }

function parseColor(text: string): Rgba | null {
  const value = NAMED[text.toLowerCase()] ?? text
  const hex = /^#([0-9a-f]{3,8})$/i.exec(value)
  if (hex) {
    let digits = hex[1]
    if (digits.length === 3 || digits.length === 4) digits = [...digits].map((d) => d + d).join('')
    if (digits.length !== 6 && digits.length !== 8) return null
    const n = (i: number) => parseInt(digits.slice(i, i + 2), 16)
    return { r: n(0), g: n(2), b: n(4), a: digits.length === 8 ? n(6) / 255 : 1 }
  }
  const fn = /^rgba?\(\s*([\d.]+%?)[\s,]+([\d.]+%?)[\s,]+([\d.]+%?)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/i.exec(value)
  if (fn) {
    const channel = (v: string) => (v.endsWith('%') ? (parseFloat(v) * 255) / 100 : parseFloat(v))
    const alpha = fn[4] === undefined ? 1 : fn[4].endsWith('%') ? parseFloat(fn[4]) / 100 : parseFloat(fn[4])
    return { r: channel(fn[1]), g: channel(fn[2]), b: channel(fn[3]), a: alpha }
  }
  return null
}

function formatColor({ r, g, b, a }: Rgba): string {
  const hex = (v: number) => Math.round(v).toString(16).padStart(2, '0')
  return `#${hex(r)}${hex(g)}${hex(b)}${a < 1 ? hex(Math.round(a * 255)) : ''}`
}

// ── The dark theme's rules ───────────────────────────────────────────────────────────────────────────────────────────
/** The hue the dark grays are tinted with: the site's teal-green (--primary, #00685f). */
const GREEN = toLch(parseColor('#00685f')!).h
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))

/**
 * Whether a colour reads as a gray: barely any colour (the light theme's slate grays), or the lavender-tinted surfaces and
 * lines (#faf8ff, #d5dcf7). Grays become the dark theme's green-tinted grays.
 */
function isNeutral({ c, h, l }: Lch): boolean {
  return c < 0.025 || (l > 0.85 && h >= 262 && h <= 300 && c < 0.045)
}

const gray = (l: number, a: number): Lch => ({ l, c: 0.01, h: GREEN, a })
/** The cards' dark gray (white in the light theme); the page (--bg) is a little darker. */
const SURFACE = 0.245

export function darkColor(color: Rgba, part: Part): Rgba {
  const lch = toLch(color)
  const { l, c, h, a } = lch
  const neutral = isNeutral(lch)
  // Light tints, grays and lines keep their contrast with the surface: what was 0.1 darker than white is 0.1 lighter than
  // the dark surface.
  const mirrored = SURFACE + (1 - l)
  switch (part) {
    case 'background':
    case 'accent': {
      if (l >= 0.975 && neutral) return fromLch(gray(0.21 + (l - 0.975) * 1.4, a)) // the page 0.221, cards (white) 0.245
      if (l < 0.4 && a < 1 && (neutral || c < 0.06)) return { r: 0, g: 0, b: 0, a: Math.min(0.75, a * 1.5) } // a dimming scrim
      if (l >= 0.75) return fromLch(neutral ? gray(mirrored, a) : { l: mirrored, c: Math.min(c, 0.08), h, a })
      if (!neutral && c >= 0.06) return fromLch({ l: clamp(l, 0.4, 0.62), c, h, a }) // accent fills: white text still reads
      if (l < 0.4) return fromLch(neutral ? gray(0.33, a) : { l: 0.33, c: Math.min(c, 0.03), h, a }) // dark panels and tips
      return fromLch(neutral ? gray(clamp(mirrored, 0.3, 0.5), a) : { l: clamp(mirrored, 0.3, 0.5), c, h, a })
    }
    case 'text': {
      // The darkest ink becomes the lightest gray (0.88, not white), lighter inks darker grays; light text stays light.
      const light = l < 0.62 ? 0.885 - 0.514 * (l - 0.21) : Math.max(l, 0.66)
      if (neutral || c < 0.05) return fromLch({ ...gray(clamp(light, 0.66, 0.92), a), c: Math.min(c, 0.01) })
      return fromLch({ l: clamp(light, 0.7, 0.86), c: Math.min(c, 0.14), h, a })
    }
    case 'border': {
      const line = clamp(mirrored, 0.27, 0.78)
      return fromLch(neutral ? gray(line, a) : { l: line, c, h, a })
    }
    case 'shadow': {
      if (!neutral && c >= 0.06) return color // a coloured glow or focus ring
      if (l > 0.6) return darkColor(color, 'border') // a light ring drawn as a shadow
      return { r: 0, g: 0, b: 0, a: Math.min(0.65, a * 2.5) }
    }
  }
}

// ── Which part a declaration's colours play ──────────────────────────────────────────────────────────────────────────
const TEXT_PROPS = new Set(['color', 'caret-color', '-webkit-text-fill-color', 'text-decoration', 'text-decoration-color', 'text-emphasis-color', 'fill', 'stroke', 'accent-color'])
const BACKGROUND_PROPS = new Set(['background', 'background-color', 'background-image'])
const SHADOW_PROPS = new Set(['box-shadow', '-webkit-box-shadow', 'text-shadow', 'filter'])
const NOT_COLOUR_BORDER = /^border(?:-[a-z-]+)?-(?:radius|width|style|collapse|spacing|image-(?:slice|width|outset|repeat))$|^border-(?:start|end)-(?:start|end)-radius$|^border-(?:top|bottom)-(?:left|right)-radius$/
const BORDER_PROP = /^(?:border(?:-[a-z-]+)?|outline(?:-color)?|column-rule(?:-color)?|scrollbar-color)$/

function partOf(prop: string): Part | null {
  const name = prop.toLowerCase()
  if (TEXT_PROPS.has(name)) return 'text'
  if (BACKGROUND_PROPS.has(name)) return 'background'
  if (SHADOW_PROPS.has(name)) return 'shadow'
  if (BORDER_PROP.test(name) && !NOT_COLOUR_BORDER.test(name)) return 'border'
  return null
}

/** A colour token's own part, from its name (--ink is text, --line a border, --primary an accent). */
function tokenPart(name: string): Part {
  if (/shadow/.test(name)) return 'shadow'
  if (/(?:^|-)(?:ink|muted|fg|text)(?:-|$)/.test(name)) return 'text'
  if (/(?:^|-)(?:line|border|ring)(?:-|$)/.test(name)) return 'border'
  if (/(?:^|-)(?:bg|white|soft|lavender|surface|badge)(?:-|$)/.test(name)) return 'background'
  return 'accent'
}

const VARIANT: Record<Exclude<Part, 'shadow' | 'accent'>, string> = { text: 'text', background: 'bg', border: 'border' }
const COLOUR = /#[0-9a-fA-F]{3,8}\b|rgba?\([^()]*\)|(?<![\w-])(?:white|black)(?![\w-])/g

/** A value with its colours (outside url()) mapped for the part they play. */
function mapColours(value: string, part: Part): string {
  return value.split(/(url\([^)]*\))/).map((piece, index) => (index % 2 === 1 ? piece : piece.replace(COLOUR, (text) => {
    const colour = parseColor(text)
    return colour ? formatColor(darkColor(colour, part)) : text
  }))).join('')
}

function hasColour(value: string): boolean {
  return value.split(/url\([^)]*\)/).some((piece) => { COLOUR.lastIndex = 0; return COLOUR.test(piece) })
}

// ── Stylesheets ──────────────────────────────────────────────────────────────────────────────────────────────────────
function darkSelector(selector: string): string {
  const trimmed = selector.trim()
  if (/^:root\b/.test(trimmed)) return trimmed.replace(/^:root/, DARK)
  if (/^html\b/.test(trimmed)) return trimmed.replace(/^html/, `html[data-theme='dark']`)
  return `${DARK} ${trimmed}`
}

/** The at-rules (@media, @supports, @keyframes) a rule sits in, innermost first. */
function atRulesAround(rule: Rule): AtRule[] {
  const found: AtRule[] = []
  for (let parent = rule.parent as Node | undefined; parent && parent.type !== 'root'; parent = parent.parent as Node | undefined) {
    if (parent.type === 'atrule') found.push(parent as AtRule)
  }
  return found
}

/** The dark rules for a stylesheet's light ones (empty when it sets no colours). */
export function darkRules(css: string, from = 'style.css'): string {
  const root: Root = postcss.parse(css, { from })
  const tokens = new Set<string>()
  root.walkDecls((decl) => {
    if (decl.prop.startsWith('--') && hasColour(decl.value)) tokens.add(decl.prop)
  })
  const out = postcss.root()
  root.walkRules((rule: Rule) => {
    const around = atRulesAround(rule)
    if (around.some((atRule) => /keyframes$/i.test(atRule.name))) return
    const dark: Declaration[] = []
    for (const node of rule.nodes ?? []) {
      if (node.type !== 'decl') continue
      const decl = node as Declaration
      if (decl.prop.startsWith('--')) {
        if (!hasColour(decl.value)) continue
        const own = tokenPart(decl.prop)
        dark.push(decl.clone({ value: mapColours(decl.value, own) }))
        if (own === 'shadow') continue
        for (const [part, suffix] of Object.entries(VARIANT) as Array<[Part, string]>) {
          dark.push(decl.clone({ prop: `${decl.prop}-${suffix}`, value: mapColours(decl.value, part) }))
        }
        continue
      }
      const part = partOf(decl.prop)
      if (!part) continue
      let value = mapColours(decl.value, part)
      if (part !== 'shadow') {
        const suffix = VARIANT[part as keyof typeof VARIANT]
        value = value.replace(/var\(\s*(--[\w-]+)\s*\)/g, (whole, name: string) => (isToken(name, tokens) ? `var(${name}-${suffix}, ${whole})` : whole))
      }
      dark.push(decl.clone({ value }))
    }
    if (dark.length === 0) return
    let node: ChildNode = postcss.rule({ selectors: rule.selectors.map(darkSelector), nodes: dark })
    for (const atRule of around) node = atRule.clone({ nodes: [node] })
    out.append(node)
  })
  return out.toString()
}

// Tokens are defined in redesign.css and used everywhere: a var() is a token's when it's one of the site's colour tokens.
const SITE_TOKENS = new Set([
  '--bg', '--white', '--ink', '--ink-2', '--muted', '--line', '--card-border', '--soft', '--primary', '--teal', '--green', '--bright',
  '--mint', '--lavender', '--neutral-badge', '--blue', '--cat-green-fg', '--cat-green-bg', '--cat-teal-fg', '--cat-teal-bg',
  '--cat-blue-fg', '--cat-blue-bg', '--cat-amber-fg', '--cat-amber-bg',
])
const isToken = (name: string, local: Set<string>) => SITE_TOKENS.has(name) || local.has(name)

/** The Vite plugin: each stylesheet followed by its dark rules. */
export default function darkTheme(): Plugin {
  return {
    name: 'job-finder-dark-theme',
    enforce: 'pre',
    transform(code, id) {
      if (!/\.css(?:$|\?)/.test(id) || id.includes('node_modules') || /[?&](?:raw|url)\b/.test(id)) return null
      const rules = darkRules(code, id)
      return rules ? { code: `${code}\n\n/* Dark theme (scripts/darkTheme.ts) */\n${rules}\n`, map: null } : null
    },
  }
}

// ── Checking the rules: `node client/scripts/darkTheme.ts [file.css ...]` ────────────────────────────────────────────
if (import.meta.url === `file://${process.argv[1]}`) {
  const { readFileSync } = await import('node:fs')
  const files = process.argv.slice(2)
  const seen = new Map<string, Set<Part>>()
  for (const file of files) {
    postcss.parse(readFileSync(file, 'utf8')).walkDecls((decl) => {
      const part = decl.prop.startsWith('--') ? tokenPart(decl.prop) : partOf(decl.prop)
      if (!part) return
      for (const text of decl.value.match(COLOUR) ?? []) {
        const key = formatColor(parseColor(text) ?? { r: 0, g: 0, b: 0, a: 1 })
        seen.set(key, (seen.get(key) ?? new Set()).add(part))
      }
    })
  }
  for (const [colour, parts] of seen) {
    const lch = toLch(parseColor(colour)!)
    console.log(`${colour.padEnd(10)} L=${lch.l.toFixed(3)} C=${lch.c.toFixed(3)} H=${lch.h.toFixed(0).padStart(3)} ${isNeutral(lch) ? 'gray ' : '     '}`
      + [...parts].map((part) => `${part} ${formatColor(darkColor(parseColor(colour)!, part))}`).join('  '))
  }
  const total = files.reduce((sum, file) => sum + darkRules(readFileSync(file, 'utf8'), file).length, 0)
  console.log(`dark rules: ${(total / 1024).toFixed(0)} KB for ${files.length} files`)
}
