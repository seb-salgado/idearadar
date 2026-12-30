import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

// Every icon in the app draws at strokeWidth 1.75, and the stroke never
// changes on hover, focus, active or selected. Fluid ships
// 1.5 at rest and 2 when lit, so reinstalling one of its components with
// `shadcn add --overwrite` brings the thickening back. These checks read the
// source, so that fails here instead of reaching the screen.
//
// Allowed: strokeWidth 1.75 and the stroke-[1.75] class. Icons that pass
// neither get 1.75 from the .tabler-icon rule in globals.css. A filled glyph
// (the App Store stars) uses one of Tabler's …Filled icons.
//
// Tabler is the only icon library. Reinstalling Fluid's icon-context brings
// Lucide back, and the last test catches that.

const root = new URL("..", import.meta.url).pathname

function tsxFiles(dir) {
  return readdirSync(join(root, dir), { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return tsxFiles(path)
    return entry.name.endsWith(".tsx") ? [path] : []
  })
}

const files = [...tsxFiles("components"), ...tsxFiles("app")]

const allowedStroke = new Set(["1.75"])

function lineOf(source, index) {
  return source.slice(0, index).split("\n").length
}

test("every icon strokeWidth is 1.75", () => {
  const offenders = []
  for (const file of files) {
    const source = readFileSync(join(root, file), "utf8")
    for (const match of source.matchAll(/strokeWidth=(?:\{([^}]*)\}|"([^"]*)"|'([^']*)')/g)) {
      const value = (match[1] ?? match[2] ?? match[3]).trim()
      if (!allowedStroke.has(value)) {
        offenders.push(`${file}:${lineOf(source, match.index)}: strokeWidth=${match[0].slice("strokeWidth=".length).replace(/\s+/g, " ")}`)
      }
    }
  }
  assert.deepEqual(offenders, [], "icons are strokeWidth 1.75 at rest and lit alike; no ternaries, no 1.5/2")
})

test("no stroke-[…] class other than stroke-[1.75]", () => {
  const offenders = []
  for (const file of files) {
    const source = readFileSync(join(root, file), "utf8")
    for (const match of source.matchAll(/\bstroke-\[([^\]]*)\]/g)) {
      if (match[1] !== "1.75") offenders.push(`${file}:${lineOf(source, match.index)}: ${match[0]}`)
    }
  }
  assert.deepEqual(offenders, [], "use stroke-[1.75], and never a hover/focus/active stroke class")
})

test("nothing transitions stroke-width", () => {
  const offenders = []
  for (const file of files) {
    const source = readFileSync(join(root, file), "utf8")
    for (const match of source.matchAll(/transition-\[[^\]]*stroke-width[^\]]*\]/g)) {
      offenders.push(`${file}:${lineOf(source, match.index)}: ${match[0]}`)
    }
  }
  assert.deepEqual(offenders, [], "the stroke never changes, so there's nothing to transition; use transition-colors")
})

test("icons that pass no strokeWidth draw at 1.75, not Tabler's 2", () => {
  const css = readFileSync(join(root, "app/globals.css"), "utf8")
  assert.match(css, /\.tabler-icon\s*\{\s*stroke-width:\s*1\.75;\s*\}/)
})

test("Tabler is the only icon library", () => {
  const sources = [...files, ...readdirSync(join(root, "lib")).filter(f => /\.tsx?$/.test(f)).map(f => join("lib", f))]
  const other = /from\s+["'](lucide-react|@phosphor-icons\/[^"']*|@heroicons\/[^"']*|@radix-ui\/react-icons|react-icons[^"']*)["']/
  const offenders = sources.flatMap(file => {
    const match = readFileSync(join(root, file), "utf8").match(other)
    return match ? [`${file}: ${match[1]}`] : []
  })
  assert.deepEqual(offenders, [], "import icons from @tabler/icons-react")
  const { dependencies } = JSON.parse(readFileSync(join(root, "package.json"), "utf8"))
  assert.equal(dependencies["lucide-react"], undefined)
})
