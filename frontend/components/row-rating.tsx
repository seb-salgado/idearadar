"use client"

import { useState } from "react"
import type { Finding, RowRating as Rating } from "@/lib/types"
import { Button } from "@/components/ui/button"
import { RadioGroup, RadioItem } from "@/components/ui/radio-group"
import { Textarea } from "@/components/ui/textarea"
import { SCORE_TIERS, scoreLabel } from "@/lib/opportunity-score"
import { clearRowRating, saveRowRating, saveRowRatingNote } from "@/lib/api"
import { focusRing } from "@/lib/focus-ring"
import { fieldTouchClass, typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** What the user can say a row is: the table's five levels, strongest first, and 0,
 *  which hides the row like a 0 from Claude. */
const LEVELS = [...SCORE_TIERS, 0]

/** Notes typed but not saved yet, per row, so a draft outlives the rating
 *  closing (a popover, a collapsed section, a tab switch) for this visit. */
const drafts = new Map<number, string>()

function levelLabel(level: number): string {
  return level === 0 ? "Not an opportunity" : scoreLabel(level)
}

/** The user's own level for a row, and an optional note. Picking Claude's level saves
 *  as an agree and any other as a disagree, so the evals read them as before.
 *  The row shows the user's level from then on; the ratings are ground truth for the
 *  evals. The panel keys its contents by row, so this starts fresh for each. */
export function RowRating({
  row, onRated,
}: {
  row: Finding
  /** The saved rating, or null once cleared. */
  onRated: (rowId: number, rating: Rating | null) => void
}) {
  const rating = row.rating
  const [note, setNote] = useState(() => drafts.get(row.id) ?? rating?.note ?? "")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save(action: () => Promise<Rating | null>, { lock = true } = {}) {
    if (lock) setSaving(true)
    setError(null)
    try {
      const saved = await action()
      // Every save carries the note (or clears it), so the draft is done.
      drafts.delete(row.id)
      onRated(row.id, saved)
      return true
    } catch (err) {
      console.error("Saving the rating failed", err)
      setError("Couldn't save. Try again.")
      return false
    } finally {
      if (lock) setSaving(false)
    }
  }

  const pick = (level: number) => save(() => saveRowRating(row.id, level === row.claude_score
    ? { verdict: "agree", note }
    : { verdict: "disagree", level, note }))
  const clear = () => {
    setNote("")
    drafts.delete(row.id)
    save(async () => { await clearRowRating(row.id); return null })
  }
  // Before a rating, the note goes with it. After, a blur saves it alone. It
  // doesn't lock the buttons: the blur fires on the mouse press that leaves
  // the box, and a lock would swallow that click on Agree or a level. Those
  // send the note too, so skip the blur save when focus went to one of them.
  const saveNote = (e: React.FocusEvent<HTMLTextAreaElement>) => {
    if (!rating || note.trim() === (rating.note ?? "")) return
    if (e.relatedTarget instanceof HTMLElement && e.relatedTarget.dataset.sendsNote) return
    save(() => saveRowRatingNote(row.id, note), { lock: false })
  }

  const chosen = rating ? (rating.verdict === "agree" ? row.claude_score : rating.level) : null

  return (
    <div className="flex flex-col gap-3">
      <RadioGroup
        size="compact" aria-label="Your rating" className="-mx-2 w-[calc(100%+1rem)]" aria-busy={saving}
        value={chosen == null ? "" : String(chosen)} onValueChange={v => { if (!saving) pick(Number(v)) }}
      >
        {LEVELS.map((level, i) => <RadioItem key={level} index={i} value={String(level)} label={levelLabel(level)} data-sends-note />)}
      </RadioGroup>

      <Textarea
        value={note}
        onChange={e => {
          setNote(e.target.value)
          drafts.set(row.id, e.target.value)
        }}
        onBlur={saveNote}
        placeholder="Why? (optional)"
        aria-label="Note"
        // The app's one focus mark in place of the textarea's own 3px ring.
        className={cn(typeClass("body"), "md:text-[length:var(--fs-body,13px)] min-h-16", fieldTouchClass, focusRing, "focus-visible:border-transparent")}
      />

      {rating && (
        <div className="flex min-h-7 items-center justify-between gap-2">
          <span className={cn(typeClass("body"), "text-muted-foreground")}>{chosen === 0 && "Hidden from the table"}</span>
          <Button variant="ghost" size="compact" className="-mr-2" onClick={clear} disabled={saving} aria-label="Clear your rating">Clear</Button>
        </div>
      )}
      {error && <p role="alert" className={cn(typeClass("body"), "text-destructive")}>{error}</p>}
    </div>
  )
}
