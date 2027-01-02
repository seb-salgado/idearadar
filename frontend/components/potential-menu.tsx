"use client"

import { useState } from "react"
import { OpportunityPotentialBadge } from "@/components/opportunity-potential-badge"
import { Button } from "@/components/ui/button"
import { DropdownContent, DropdownMenu, DropdownTrigger } from "@/components/ui/dropdown"
import { MenuItem } from "@/components/ui/menu-item"
import { Tooltip } from "@/components/ui/tooltip"
import { saveRowRating } from "@/lib/api"
import { SCORE_TIERS, scoreLabel } from "@/lib/opportunity-score"
import { scoreReason } from "@/lib/score-reason"
import { typeClass } from "@/lib/type-scale"
import type { Finding, RowRating } from "@/lib/types"
import { cn } from "@/lib/utils"

/** The table's five levels, strongest first, and 0, which hides the row like a 0
 *  from Claude. */
const LEVELS = [...SCORE_TIERS, 0]
const labelOf = (level: number | null) => level === 0 ? "Not an opportunity" : scoreLabel(level)

/** A finding's level, which opens the menu to change it: the same tags, with a
 *  tick on the current one. The tag alone is the button, as in Linear. Why it got that level is
 *  in the tooltip. Picking Claude's own level saves as an agree and any other as a
 *  disagree: the ratings are ground truth for the evals. */
export function PotentialMenu({ row, onRated }: {
  row: Finding
  onRated: (rowId: number, rating: RowRating) => void
}) {
  const [open, setOpen] = useState(false)
  /** On its way to the server, and shown already. */
  const [picked, setPicked] = useState<number | null>(null)
  const [failed, setFailed] = useState(false)
  const level = picked ?? row.score
  const reason = scoreReason(row)

  async function pick(next: number) {
    if (picked !== null || next === row.score) return
    setPicked(next)
    setFailed(false)
    try {
      // A note from when ratings had one stays.
      const note = row.rating?.note
      onRated(row.id, await saveRowRating(row.id, next === row.claude_score ? { verdict: "agree", note } : { verdict: "disagree", level: next, note }))
    } catch (err) {
      console.error("Saving the level failed", err)
      setFailed(true)
    } finally {
      setPicked(null)
    }
  }

  return (
    <div className="flex items-center gap-2">
      <DropdownMenu open={open} onOpenChange={setOpen} size="compact">
        <Tooltip content={reason} forceOpen={open || !reason ? false : undefined} className="max-w-64 text-pretty">
          <DropdownTrigger
            render={
              // 4px around the 24px badge, which lights on hover: the only sign it can be
              // changed. The badge stays in line with the values above and below.
              <Button
                variant="ghost" size="compact" active={open}
                aria-label={[`Potential: ${labelOf(level)}`, reason].filter(Boolean).join(". ")} className="-ml-1 h-8 px-1"
              >
                <OpportunityPotentialBadge score={level} />
              </Button>
            }
          />
        </Tooltip>
        <DropdownContent align="start" checkedIndex={LEVELS.findIndex(l => l === level)} className="w-44">
          {LEVELS.map((l, n) => <MenuItem key={l} index={n} label={labelOf(l)} display={<OpportunityPotentialBadge score={l} />} checked={l === level} onSelect={() => pick(l)} />)}
        </DropdownContent>
      </DropdownMenu>
      {failed && <p role="alert" className={cn(typeClass("body"), "text-destructive")}>Couldn’t save. Try again.</p>}
    </div>
  )
}
