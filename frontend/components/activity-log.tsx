"use client"

import type { ReactNode } from "react"
import { IconAlertCircle, IconPlayerPause } from "@tabler/icons-react"
import { AppIcon } from "@/components/app-icon"
import { Accordion, AccordionContent, AccordionGroup, AccordionItem, AccordionTrigger } from "@/components/ui/accordion"
import { withStars } from "@/components/chat-lines"
import { explain, flagOf, openAtFirst, opens, type RunStep, type StepApp, type StepStatus } from "@/lib/activity"
import { fontWeights } from "@/lib/font-weight"
import { plural } from "@/lib/format"
import { shortAppName } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** The chevron follows the words instead of sitting at the far edge. */
const chevronAfter = "[&>span:first-child]:flex-initial [&>span:first-child]:min-w-0"

/** An outlined box with its name and, under a divider, what's inside. */
export function ActivityBox({ title, children }: { title: string; children: ReactNode }) {
  return (
    // Not an AccordionGroup: a group would also draw its focus ring for a row
    // of the one inside.
    <Accordion type="multiple" className="w-full rounded-xl border border-border">
      <AccordionItem value="box" highlight="trigger">
        {/* 4px in, so the row's 8px corners nest in the box's 12px ones. */}
        <div className="p-1">
          <AccordionTrigger headingLevel={4}>{title}</AccordionTrigger>
        </div>
        <AccordionContent>
          {/* The negative margins take back the panel's own padding, so the
              divider reaches both edges and the body sets its own. */}
          <div className="-mx-3 -mb-3 -mt-1 border-t border-border p-4">{children}</div>
        </AccordionContent>
      </AccordionItem>
    </Accordion>
  )
}

/** What a run did, step by step: an outlined list of rows, each opening to what
 *  happened and the log's own lines. Closed it is a plain line, its name and how
 *  long the run took: an outline around that was too much, and what went wrong
 *  is said inside. */
export function RunLog({ steps, duration, children }: {
  steps: RunStep[]
  duration: string | null
  /** Under the steps. */
  children?: ReactNode
}) {
  if (!steps.length) return <p className={cn(typeClass("body"), "text-muted-foreground")}>No details were kept for this run</p>
  return (
    // The row brings 12px of its own, so its words line up with the event's.
    <div className="-mx-3">
      <Accordion type="multiple" className="w-full">
        <AccordionItem value="log" highlight="trigger">
          <div className="w-fit max-w-full">
            <AccordionTrigger headingLevel={4} className={chevronAfter}>
              <span className="flex gap-x-1.5">
                {/* Dark while closed too, or the time beside it is the same grey. */}
                <span className="text-foreground">Run log</span>
                {duration && <Quiet><span className="sr-only">took </span>{duration}</Quiet>}
              </span>
            </AccordionTrigger>
          </div>
          <AccordionContent>
            <AccordionGroup type="multiple" highlight="trigger" defaultValue={openAtFirst(steps)} className="w-full rounded-xl border border-border">
              {steps.map((s, i) => (
                // By index, not `not-first:`: the group draws its hover fill as
                // its first child, so row one would gain a line on hover.
                <AccordionItem key={i} value={String(i)} index={i} className={cn("relative p-1", i > 0 && "before:absolute before:inset-x-4 before:top-0 before:h-px before:bg-border")}>
                  <AccordionTrigger headingLevel={5} className={cn("py-1.5", chevronAfter)}>
                    <span className="flex flex-wrap gap-x-3">
                      <span className="min-w-0 break-words">{s.label}</span>
                      {s.result && <Quiet>{s.result}</Quiet>}
                      {flagOf(s) && <Problem status={s.status}>{flagOf(s)!}</Problem>}
                    </span>
                  </AccordionTrigger>
                  <AccordionContent>
                    <div className="flex flex-col gap-3">
                      {opens(s) && <StepDetail step={s} />}
                      {s.lines.length > 0 && <Lines lines={s.lines} />}
                    </div>
                  </AccordionContent>
                </AccordionItem>
              ))}
            </AccordionGroup>
            {children}
          </AccordionContent>
        </AccordionItem>
      </Accordion>
    </div>
  )
}

/** Stays regular in a row whose name turns semibold when it opens. */
function Quiet({ children }: { children: ReactNode }) {
  return <span className="text-muted-foreground tabular-nums" style={{ fontVariationSettings: fontWeights.normal }}>{children}</span>
}

/** Red for what failed, muted for what a second try fixed or never ran. The
 *  words beside it always say the same. */
function Problem({ status, children }: { status: StepStatus; children: string }) {
  const Icon = status === "skipped" ? IconPlayerPause : IconAlertCircle
  return (
    <span className="flex min-w-0 gap-1.5 text-foreground" style={{ fontVariationSettings: fontWeights.normal }}>
      <Icon
        aria-hidden size={16} strokeWidth={1.75}
        className={cn("my-0.5 shrink-0", status === "failed" || status === "stopped" ? "text-destructive" : "text-muted-foreground")}
      />
      <span className="min-w-0">{children}</span>
    </span>
  )
}

/** Everything a step has besides its own line and the log's. */
function StepDetail({ step }: { step: RunStep }) {
  const why = explain(step)
  return (
    <div className="flex flex-col gap-2 text-muted-foreground">
      {why && <p className="max-w-prose text-pretty break-words">{why}</p>}
      {step.details.map(d => <p key={d} className="max-w-prose text-pretty break-words">{d}</p>)}
      {step.apps.length > 0 && <StepApps apps={step.apps} />}
      {step.note && <p className="max-w-prose text-pretty break-words text-foreground"><span className="sr-only">Agent note: </span>{step.note}</p>}
    </div>
  )
}

function StepApps({ apps }: { apps: StepApp[] }) {
  return (
    <ul>
      {apps.map(a => (
        <li key={a.name} className="flex gap-2 py-1">
          <AppIcon appId={a.app_id ?? ""} appName={a.name} decorative className="size-5" />
          <span className="flex min-w-0 flex-wrap gap-x-2">
            <span className="min-w-0 text-foreground">{shortAppName(a.name)}</span>
            {/* A failed one says it with the icon. */}
            {!(a.failed && a.said) && <span className="tabular-nums">
              {a.said !== undefined ? withStars(a.said) : <>{plural(a.reviews, "review")}{a.findings !== null && `, ${a.findings ? plural(a.findings, "finding") : "no findings"}`}</>}
            </span>}
            {a.failed && <Problem status="failed">{a.said ?? (a.why ? `Couldn’t be read. ${a.why}` : "Couldn’t be read")}</Problem>}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** The log as it was written, with each line's number in the whole log (it has
 *  no times). A line that carries an error is the darker one. */
function Lines({ lines }: { lines: RunStep["lines"] }) {
  return (
    <div role="list" aria-label="Log lines" className={cn(typeClass("caption"), "rounded-lg border border-border px-3 py-2 font-mono")}>
      {lines.map(l => (
        <div key={l.n} role="listitem" className="flex gap-3 py-0.5">
          <span aria-hidden className="w-4 shrink-0 select-none text-right text-muted-foreground tabular-nums">{l.n}</span>
          <span className={cn("min-w-0 break-words", l.error ? "text-foreground" : "text-muted-foreground")}>{l.text}</span>
        </div>
      ))}
    </div>
  )
}
