import type { RepeatValue } from "./types.ts"

/** How often a loop can repeat, in the order the menus list them. */
export const SCHEDULES: { value: RepeatValue; label: string }[] = [
  { value: "off", label: "Off" },
  { value: "weekly", label: "Weekly" },
  { value: "biweekly", label: "Every 2 weeks" },
  { value: "monthly", label: "Monthly" },
]
