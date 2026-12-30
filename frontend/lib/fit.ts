/** How the Findings table and ⌘K's app chips share out a row's width. */

export type FluidId = "name" | "app"

/** Unmet need is never cut or wrapped to make room for another column: it's as
 *  wide as its longest name, and `ideal` is its least. As room runs out:
 *  1. Description gives way, down to `floor`.
 *  2. Found in shrinks from `ideal` (two app names whole and the "+1") to `floor`.
 *  3. Description shrinks to `min`, its header.
 *  4. Only then is Unmet need cut, still on one line, down to its `floor`.
 *  Past that the table scrolls sideways. */
export const FLUID_WIDTHS = {
  name: { ideal: 360, floor: 150 },
  app: { ideal: 290, floor: 110 },
} as const
export const REST_WIDTH = { id: "description", floor: 120, min: 96 } as const

/** The widths of the `fluid` columns shown and of Description, out of `room`:
 *  the box less every other column. `longestName` is what the longest name
 *  takes on one line. Rounded down, so the sum never passes the box by a
 *  pixel. With Description hidden, Unmet need takes the rest: left to
 *  DataTable, it went to Reviews, a hole after a two-digit number. */
export function fitWidths(room: number, fluid: FluidId[], restShown: boolean, longestName = 0): Record<string, number> {
  const out: Record<string, number> = {}
  for (const id of fluid) out[id] = FLUID_WIDTHS[id].ideal
  if ("name" in out) out.name = Math.max(out.name, Math.ceil(longestName))
  if (restShown) out[REST_WIDTH.id] = REST_WIDTH.floor

  let short = Object.values(out).reduce((sum, w) => sum + w, 0) - room
  const shrink = (id: string, least: number) => {
    if (!(id in out) || short <= 0) return
    const cut = Math.min(short, Math.max(0, out[id] - least))
    out[id] = Math.floor(out[id] - cut)
    short -= cut
  }
  shrink("app", FLUID_WIDTHS.app.floor)
  shrink(REST_WIDTH.id, REST_WIDTH.min)
  shrink("name", FLUID_WIDTHS.name.floor)

  if (short < 0) {
    const spare = restShown ? REST_WIDTH.id : "name"
    if (spare in out) out[spare] += Math.floor(-short)
  }
  return out
}

/** How many of `chips` (their widths, of `total` in all) fit on one row with
 *  the "+N" for the rest. At least one: alone, it's cut short instead. */
export function chipsThatFit(chips: number[], total: number, more: number, gap: number, room: number): number {
  for (let n = chips.length; n > 1; n--) {
    const row = chips.slice(0, n).reduce((sum, w) => sum + w, 0) + gap * (n - 1)
    if (row + (n < total ? gap + more : 0) <= room) return n
  }
  return Math.min(1, chips.length)
}
