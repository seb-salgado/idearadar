import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

// Every tag in the app is <Badge> from components/ui/badge.tsx. These checks
// read the source, so a hand-made pill or a reinstall that drops the local
// fixes fails here instead of reaching the screen.

const root = new URL("..", import.meta.url).pathname
const badgeSource = readFileSync(join(root, "components/ui/badge.tsx"), "utf8")

function tsxFiles(dir) {
  return readdirSync(join(root, dir), { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return tsxFiles(path)
    return entry.name.endsWith(".tsx") ? [path] : []
  })
}

// The app's own components; components/ui is the library itself.
const appFiles = [...tsxFiles("components"), ...tsxFiles("app")].filter(f => !f.startsWith("components/ui/"))

test("Badge pins its label to regular weight and Title Case", () => {
  assert.match(badgeSource, /font-normal capitalize/,
    "badge.tsx lost `font-normal capitalize`: a reinstall with --overwrite drops it, add it back")
  assert.match(badgeSource, /fontVariationSettings: fontWeights\.normal/,
    "badge.tsx lost the wght pin: without it a badge inherits its parent's weight")
})

test("no component hand-rolls a pill instead of using <Badge>", () => {
  const offenders = []
  for (const file of appFiles) {
    const source = readFileSync(join(root, file), "utf8")
    for (const [, classes] of source.matchAll(/className="([^"]*)"/g)) {
      // A tag shape: a fully rounded box with horizontal padding and a fill.
      if (/\brounded-full\b/.test(classes) && /\bpx-/.test(classes) && /\bbg-/.test(classes)) {
        offenders.push(`${file}: "${classes}"`)
      }
    }
  }
  assert.deepEqual(offenders, [], "use <Badge> from @/components/ui/badge for these")
})

test("no call site overrides a badge's weight, case or text size", () => {
  const offenders = []
  for (const file of appFiles) {
    const source = readFileSync(join(root, file), "utf8")
    for (const [tag] of source.matchAll(/<Badge\b[^>]*>/g)) {
      const classes = tag.match(/className="([^"]*)"/)?.[1] ?? ""
      if (/\b(font-|uppercase|lowercase|normal-case|tracking-|text-\[)/.test(classes)) {
        offenders.push(`${file}: ${tag.replace(/\s+/g, " ")}`)
      }
    }
  }
  assert.deepEqual(offenders, [], "Badge sets its own type; pass color/size/variant instead")
})

test("compact badges keep the 12px caption, not the compact step's 11px", () => {
  // Local line in badge.tsx: a reinstall with --overwrite brings back
  // `--fs-caption-compact` (11px), and no text in the app goes under 12px.
  const compact = badgeSource.match(/compact:\s*"([^"]*)"/)?.[1] ?? ""
  assert.match(compact, /text-\[length:var\(--fs-caption,12px\)\]/,
    "badge.tsx's compact size lost its 12px caption: a reinstall with --overwrite drops it, add it back")
  assert.doesNotMatch(compact, /caption-compact|11px/,
    "badge.tsx's compact size is back on the 11px compact caption")
})

test("the potential tags keep their own fill and text, in light and dark", () => {
  // Local lines in badge.tsx: a reinstall with --overwrite drops them.
  assert.match(badgeSource, /var\(--tag-\$\{color\}\)/, "badge.tsx lost the --tag-* fills, add them back")
  assert.match(badgeSource, /clay:/, "badge.tsx lost the clay color of a Low potential, add it back")
  const [light, dark] = readFileSync(join(root, "app/colors.css"), "utf8").split(/^\.dark \{/m)
  const luminance = hex => [1, 3, 5]
    .map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(c => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
    .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0)
  for (const [mode, css] of [["light", light], ["dark", dark]]) {
    for (const color of ["green", "blue", "amber", "clay"]) {
      const value = name => css.match(new RegExp(`--${name}: (#[0-9a-f]{6});`))?.[1]
      const pair = [value(`tag-${color}`), value(`tag-${color}-text`)]
      assert.ok(pair.every(Boolean), `${mode} mode has no --tag-${color} fill or text`)
      const [low, high] = pair.map(luminance).sort((a, b) => a - b)
      assert.ok((high + 0.05) / (low + 0.05) >= 4.5, `${color} tag text is under 4.5:1 in ${mode} mode`)
    }
  }
})

test("a count is a step smaller than a tag, with the same 12px number", () => {
  const box = badgeSource.match(/const countBox = "([^"]*)"/)?.[1] ?? ""
  assert.equal(box, "h-[18px] px-[5px] rounded-md",
    "badge.tsx lost the count's own box: a reinstall with --overwrite drops it, add it back")
  assert.match(badgeSource, /isCount && countBox/)
})
