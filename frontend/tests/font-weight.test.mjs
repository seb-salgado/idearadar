import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

// Nothing in the app is heavier than medium, and text is two colors. Medium is Fluid's `fontWeights.semibold`, which is wght 550
// despite its name. Fluid also ships a 700 `bold`, and reinstalling it with
// `shadcn add --overwrite` brings that back, so these checks read the source.

const root = new URL("..", import.meta.url).pathname
const HEAVIEST = 550

function files(dir, pattern) {
  return readdirSync(join(root, dir), { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return files(path, pattern)
    return pattern.test(entry.name) ? [path] : []
  })
}

const sources = ["app", "components", "lib"].flatMap(dir => files(dir, /\.(tsx?|css)$/))

function offenders(list, regex, isBad = () => true) {
  return list.flatMap(file => {
    const source = readFileSync(join(root, file), "utf8")
    return [...source.matchAll(regex)]
      .filter(isBad)
      .map(m => `${file}:${source.slice(0, m.index).split("\n").length}: ${m[0]}`)
  })
}

test("no Tailwind weight classes: use fontWeights.semibold", () => {
  assert.deepEqual(offenders(sources, /(?<![\w-])font-(medium|semibold|bold|extrabold|black)(?![\w-])/g), [])
})

test("no weight above 550, in a token, a class or CSS", () => {
  const heavy = m => Number(m[1]) > HEAVIEST
  assert.deepEqual(offenders(sources, /['"]wght['"][\s_]*(\d+)/g, heavy), [])
  assert.deepEqual(offenders(sources, /font-?[wW]eight:\s*["']?(\d+)/g, heavy), [])
  assert.deepEqual(offenders(sources, /fontWeights\.bold\b|font-weight:\s*bold/g), [])
})

test("the app's own text uses foreground or muted, never an opacity step", () => {
  const own = sources.filter(f => f.endsWith(".tsx") && !f.startsWith("components/ui/"))
  assert.deepEqual(offenders(own, /(?<![\w-])text-(muted-)?foreground\/\d+/g), [])
})
