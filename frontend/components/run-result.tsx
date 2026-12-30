"use client"

import { Choices } from "@/components/chat-choices"
import { AssistantLine, withStars } from "@/components/chat-lines"
import { FoundInIcons } from "@/components/found-in"
import { OpportunityPotentialBadge } from "@/components/opportunity-potential-badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardGroup, CardHeader, CardTitle } from "@/components/ui/card"
import { byScore } from "@/lib/activity"
import { unused } from "@/lib/chat-turns"
import { fontWeights } from "@/lib/font-weight"
import { displayName, plural } from "@/lib/format"
import { resultOf, underCard, type LoopBefore, type Paragraph } from "@/lib/run-text"
import { typeClass } from "@/lib/type-scale"
import type { Choice, RunFinding, RunRecord } from "@/lib/types"
import { useRunActivity } from "@/lib/use-run-activity"
import { cn } from "@/lib/utils"

/** What came of a run: its unmet needs as cards, then what those can't say.
 *  Without any, the assistant's own message. */
export function RunResultMessage({ run, choices, before, onChoose, onOpenFinding, onViewFindings, onOpenLoop }: {
  run: RunRecord
  choices: Choice[]
  before?: LoopBefore
  /** Rejects when the server refuses it. */
  onChoose: (choice: Choice) => Promise<unknown> | void
  /** Both are left out when there is no loop to see them in. */
  onOpenFinding?: (id: number) => void
  onViewFindings?: () => void
  onOpenLoop?: (loopId: number) => void
}) {
  const activity = useRunActivity(run)
  const words = resultOf(run, before)
  if (!words) return null
  const expected = !!run.result?.unmet_needs
  // A moment, so the message doesn't turn into the card.
  if (expected && activity === undefined) return null
  // One that isn't in the table can't be viewed there.
  const needs = expected ? byScore(activity?.findings.filter(f => f.finding_id !== null) ?? []) : []
  const carded = needs.length > 0
  const paragraphs = carded ? underCard(run, words) : words.paragraphs
  return (
    <div className="flex w-full flex-col items-start gap-3">
      {carded && <Needs needs={needs} reviews={run.result!.reviews_read} onOpenFinding={onOpenFinding} onViewFindings={onViewFindings} />}
      {paragraphs.length > 0 && <AssistantLine>{paragraphs.map(line)}</AssistantLine>}
      <Choices
        choices={unused(choices)} quiet={carded} onChoose={onChoose} onOpenLoop={onOpenLoop}
        first={!carded && words.viewFindings && onViewFindings && <Button size="compact" onClick={onViewFindings}>View findings</Button>}
      />
    </div>
  )
}

const line = (p: Paragraph, i: number) => typeof p === "string" ? withStars(p) : (
  <span key={i}>{p[0]}<span style={{ fontVariationSettings: fontWeights.semibold }}>{p[1]}</span>{p[2]}</span>
)

const FEW = 4

/** A card for each unmet need, strongest first. The count is on the page, so
 *  it doesn't read as one more run log. */
function Needs({ needs, reviews, onOpenFinding, onViewFindings }: {
  needs: RunFinding[]
  reviews: number
  onOpenFinding?: (id: number) => void
  onViewFindings?: () => void
}) {
  // A line that hides one takes the room of that one.
  const shown = needs.length > FEW + 1 ? needs.slice(0, FEW) : needs
  const rest = needs.length - shown.length
  return (
    <section data-card="result" aria-label="Unmet needs" className="flex w-full max-w-130 flex-col gap-3">
      <h3 className={cn(typeClass("body"), "flex flex-wrap gap-x-2")}>
        <span style={{ fontVariationSettings: fontWeights.semibold }}>{plural(needs.length, "unmet need")}</span>
        {reviews > 0 && <span className="tabular-nums text-muted-foreground">in {plural(reviews, "review")}</span>}
      </h3>
      <CardGroup separated border="outlined" className="w-full">
        {shown.map(f => {
          const open = onOpenFinding && (() => onOpenFinding(f.finding_id!))
          return (
            <Card key={f.finding_id} label={displayName(f.name)} onClick={open}>
              <CardHeader className="gap-x-3">
                <CardTitle className={typeClass("body")}><span className="capitalize">{displayName(f.name)}</span></CardTitle>
                {/* 24px beside a 20px line, so 2px over it on both sides. */}
                <CardAction className="z-auto -mt-0.5 flex"><OpportunityPotentialBadge score={f.score} /></CardAction>
                {f.description && <CardDescription className={cn(typeClass("body"), "col-start-1")}>{f.description}</CardDescription>}
              </CardHeader>
              <CardContent>
                {/* Over the card's own click target, so the names show on hover. */}
                <div className={cn("relative z-30 w-fit", open && "cursor-pointer")} onClick={open}><FoundInIcons apps={f.apps} /></div>
              </CardContent>
            </Card>
          )
        })}
      </CardGroup>
      {(rest > 0 || onViewFindings) && (
        <div className={cn(typeClass("body"), "flex items-center gap-3")}>
          {onViewFindings && <Button size="compact" onClick={onViewFindings}>View findings</Button>}
          {rest > 0 && <span className="tabular-nums text-muted-foreground">{rest} more</span>}
        </div>
      )}
    </section>
  )
}
