import { test } from "node:test"
import assert from "node:assert/strict"
import { readdirSync, readFileSync } from "node:fs"

const DEMO = new URL("../public/demo/", import.meta.url)
const findings = readdirSync(DEMO)
  .filter(name => name.endsWith(".json"))
  .flatMap(name => JSON.parse(readFileSync(new URL(name, DEMO), "utf8")).findings ?? [])

// A visitor hasn't rated anything yet, so no finding may look like somebody did.
test("no finding in the demo comes rated", () => {
  assert.ok(findings.length)
  assert.deepEqual(findings.filter(f => f.rating !== null).map(f => f.id), [])
})

test("every finding in the demo shows Claude's own level", () => {
  assert.deepEqual(findings.filter(f => f.score !== f.claude_score).map(f => f.id), [])
})
