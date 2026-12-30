/**
 * How many findings each watchlist showed last, remembered in the browser. The
 * tab holds that number's room while the findings load, so the tabs after it
 * don't move when they land.
 */
const keyOf = (loopId: number) => `idearadar.findings-count.${loopId}`

/** Null when it was never seen here, or storage is blocked. */
export function readLastCount(loopId: number): number | null {
  try {
    const raw = window.localStorage.getItem(keyOf(loopId))
    return raw !== null && /^\d+$/.test(raw) ? Number(raw) : null
  } catch {
    return null
  }
}

export function saveLastCount(loopId: number, count: number) {
  try {
    window.localStorage.setItem(keyOf(loopId), String(count))
  } catch {
    // Storage blocked: a two-digit place is held instead.
  }
}
