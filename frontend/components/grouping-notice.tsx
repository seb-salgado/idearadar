"use client"

import type { ReactNode } from "react"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/**
 * Says how many findings aren't sorted yet, so they aren't silently missing
 * from the Findings table and the Insights tab's shared needs. `children` is
 * the button that sorts them.
 */
export function GroupingNotice({ ungrouped: n, children }: { ungrouped: number; children: ReactNode }) {
  if (!n) return null
  return (
    <div role="status" className={cn(typeClass("caption"), "flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-2 text-muted-foreground")}>
      <span>{n} {n === 1 ? "finding isn’t" : "findings aren’t"} sorted into the table yet.</span>
      {children}
    </div>
  )
}
