import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

// What the first screen downloads. Reinstalling a Fluid component with
// `shadcn add --overwrite` can bring back a second copy of Motion or the
// table's date picker, and one plain import undoes a lazy part.

const root = new URL("..", import.meta.url).pathname
const files = ["app", "components", "hooks", "lib"].flatMap(dir =>
  readdirSync(join(root, dir), { recursive: true }).filter(f => /\.tsx?$/.test(f)).map(f => join(dir, f)))
const read = file => readFileSync(join(root, file), "utf8")

test("Motion comes from motion/react only, so the app has one copy", () => {
  assert.deepEqual(files.filter(f => /from ["']framer-motion["']/.test(read(f))), [])
})

/** Files that import `path` with the page. A type costs nothing, and the picker's
 *  own files can import each other. */
const importers = path => files.filter(f => !f.includes("/date-picker") &&
  new RegExp(`^(import(?! type)|export(?! type)|\\}) [^;\\n]*from ["']@/components/${path}["']`, "m").test(read(f)))

for (const part of ["chat", "charts-tab", "activity-tab", "command-palette", "search-page", "new-loop-dialog", "run-dialog", "ui/date-picker", "ui/date-picker-core", "ui/calendar"]) {
  test(`${part} loads apart from the page`, () => assert.deepEqual(importers(part), []))
}
