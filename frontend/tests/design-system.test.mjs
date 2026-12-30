import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

// The app follows Fluid Functionalism's own sizes, type, radii and surfaces
// (UI audit, 2026-12-30). These read the source, so a one-off value fails here
// instead of reaching the screen. components/ui is the library itself.

const root = new URL("..", import.meta.url).pathname
const read = file => readFileSync(join(root, file), "utf8")

function tsxFiles(dir) {
  return readdirSync(join(root, dir), { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return tsxFiles(path)
    return entry.name.endsWith(".tsx") ? [path] : []
  })
}

const appFiles = [...tsxFiles("components"), ...tsxFiles("app")].filter(f => !f.startsWith("components/ui/"))

function offenders(regex, isBad = () => true) {
  return appFiles.flatMap(file => {
    // Comments may name the classes they rule out.
    const source = read(file).replace(/\/\*[\s\S]*?\*\/|(?<=^|\s)\/\/.*$/gm, c => c.replace(/[^\n]/g, " "))
    return [...source.matchAll(regex)].filter(isBad)
      .map(m => `${file}:${source.slice(0, m.index).split("\n").length}: ${m[0]}`)
  })
}

test("type comes from typeClass(), never a raw size", () => {
  // The new chat's heading keeps its 22px, a size the scale has no step for.
  const kept = m => m[0] !== "text-[22px]"
  assert.deepEqual(offenders(/(?<![\w-])(text-(xs|sm|base|lg|xl|\dxl)|text-\[\d[^\]]*\]|tracking-[\w[\].-]+)(?![\w-])/g, kept), [])
})

test("corners come from Tailwind's scale; only 1-3px marks and app icons are hand-set", () => {
  assert.deepEqual(offenders(/rounded(?:-[a-z]+)?-\[(\d+)px\]/g, m => Number(m[1]) > 3), [])
  assert.doesNotMatch(read("app/globals.css"), /^\s*--radius/m,
    "globals.css sets --radius again: Fluid's code assumes Tailwind's own 6/8/12")
})

test("no surface off the ladder and no hand-written elevation", () => {
  assert.deepEqual(offenders(/(?<![\w-])bg-(background|popover|card)(?![\w-])/g), [])
  assert.deepEqual(offenders(/(?<![\w-])shadow-(xs|sm|md|lg|xl|2xl)(?![\w-])/g), [])
})

test("one focus mark, from lib/focus-ring.ts", () => {
  assert.deepEqual(offenders(/focus-visible:(?:after:)?(ring-[[(]color|outline-\d)[^\s"'`]*/g), [])
})

// One size-8 is allowed: the 32px box around a 16px icon that the sidebar and
// the New watchlist page use, where icon-compact's 14px is too small.
test("a Button's size comes from its size prop", () => {
  const bad = appFiles.flatMap(file =>
    [...read(file).matchAll(/<Button\b(?:[^>"{]|"[^"]*"|\{[^{}]*\})*>/g)]
      .filter(([tag]) => !(/size="icon"/.test(tag) && /(?<![\w-])size-8(?![\w-])/.test(tag)))
      .filter(([tag]) => /(?<![\w-])(size-\d|h-\d|px-\d|text-\[)/.test(tag.match(/className="([^"]*)"/)?.[1] ?? ""))
      .map(([tag]) => `${file}: ${tag.replace(/\s+/g, " ").slice(0, 120)}`))
  assert.deepEqual(bad, [])
})

test("the local lines a reinstall would drop are still there", () => {
  assert.doesNotMatch(read("components/ui/badge.tsx"), /15%, var\(--background\)/,
    "badge.tsx tints over --background again: tags turn into dark holes in dark mode")
  assert.match(read("components/ui/switch.tsx"), /"var\(--tint\)"/, "switch.tsx lost its see-through off track")
  assert.ok(!/isBodyRow\s*\?\s*fontWeights\.normal/.test(read("components/ui/table.tsx")), "table.tsx has semibold headers again")
  assert.ok(/line && \(\s*<FluidHoverHighlight/.test(read("components/ui/tabs-subtle.tsx")), "underline tabs lost their hover fill")
})

test("the page says whether it is light or dark, which Fluid's red buttons need", () => {
  const css = read("app/globals.css")
  assert.ok(/^:root \{[^}]*color-scheme: light;/m.test(css) && /^\.dark \{[^}]*color-scheme: dark;/m.test(css),
    "globals.css lost color-scheme: light-dark() colors resolve to nothing without it")
})

test("the Findings list holds no room for the selection bar while nothing is ticked", () => {
  const table = read("components/grouped-data-table.tsx")
  assert.match(table, /paddingBottom: barUp \? BAR_ROOM : LIST_END/)
  assert.doesNotMatch(table, /overflow-y-auto[^"]*\bpb-/, "a fixed bottom padding is back under the last row")
})

test("the message box has one 1px edge in dark mode", () => {
  assert.match(read("components/chat.tsx"), /dark:shadow-none dark:ring-1/, "Fluid's inset edge and ours add up to 2px again")
})
