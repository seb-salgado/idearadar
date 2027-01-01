import type { Loop, RepeatValue } from "./types.ts"

/** How often a loop can repeat, in the order the menus list them. */
export const SCHEDULES: { value: RepeatValue; label: string }[] = [
  { value: "off", label: "Off" },
  { value: "weekly", label: "Weekly" },
  { value: "biweekly", label: "Every 2 weeks" },
  { value: "monthly", label: "Monthly" },
]

/** How often the loop repeats, in one value. */
export function repeatOf(loop: Pick<Loop, "schedule_enabled" | "schedule_interval">): RepeatValue {
  if (!loop.schedule_enabled) return "off"
  return (loop.schedule_interval as RepeatValue | null) ?? "weekly"
}
