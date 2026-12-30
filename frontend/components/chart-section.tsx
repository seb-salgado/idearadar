import type { ReactNode } from "react"
import { SectionTitle } from "@/components/section-title"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** One chart on the Insights tab: straight on the page, as everything in
 *  Findings and Activity is, with a line across the whole tab before the next
 *  one (no box around a chart). */
export function ChartSection({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="min-w-0 border-b border-border px-4 py-6 last:border-b-0">
      <div className="mb-4 flex min-h-6 items-center justify-between gap-3">
        <SectionTitle>{title}</SectionTitle>
        {aside}
      </div>
      {children}
    </section>
  )
}

export function Nothing({ children }: { children: ReactNode }) {
  return <p className={cn(typeClass("body"), "py-6 text-center text-muted-foreground")}>{children}</p>
}
