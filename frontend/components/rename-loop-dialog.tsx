"use client"

import { useEffect, useRef, useState, type FormEvent } from "react"
import { ProblemLine } from "@/components/problem-line"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { InputField, InputGroup } from "@/components/ui/input-group"
import { isTaken } from "@/lib/new-loop"
import { problemOf, Refused, type Problem } from "@/lib/refused"

/** Renames a loop, from its ⋯ in the sidebar. Mounted anew for
 *  each opening, so it always starts with the name of today. */
export function RenameLoopDialog({ open, name, others, onClose, onRename }: {
  open: boolean
  name: string
  /** The other loops, whose names are taken. */
  others: { name: string }[]
  onClose: () => void
  /** Rejects when the server refuses. */
  onRename: (name: string) => Promise<void>
}) {
  const [typed, setTyped] = useState(name)
  const [saving, setSaving] = useState(false)
  /** What the server refused, until the name changes. */
  const [refused, setRefused] = useState<{ problem: Problem; code?: string } | null>(null)
  const field = useRef<HTMLDivElement>(null)
  const next = typed.trim()
  const nameTaken = !saving && (isTaken(next, others) || refused?.code === "name_taken")

  // After the closing menu has given the cursor back to its button.
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const input = field.current?.querySelector("input")
      input?.focus({ preventScroll: true })
      input?.select()
    })
    return () => cancelAnimationFrame(frame)
  }, [])

  async function save(e: FormEvent) {
    e.preventDefault()
    if (saving || !next || next === name) return
    setSaving(true)
    setRefused(null)
    try {
      await onRename(next)
      // Still saving, so nothing changes in it while it closes.
      onClose()
    } catch (err) {
      setRefused({ problem: problemOf(err), code: err instanceof Refused ? err.detail.code : undefined })
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={next => { if (!next && !saving) onClose() }}>
      <DialogContent>
        <DialogHeader><DialogTitle>Rename watchlist</DialogTitle></DialogHeader>
        <form onSubmit={save}>
          <InputGroup className="w-full">
            {/* Read-only while it saves, not off, which would drop the cursor.
                100 is the most the server takes. */}
            <InputField
              ref={field} index={0} label="Name" autoComplete="off" maxLength={100} readOnly={saving}
              value={typed} onChange={value => { setTyped(value); setRefused(null) }}
              error={nameTaken ? "A watchlist already has that name." : undefined}
            />
          </InputGroup>
          <ProblemLine problem={nameTaken ? null : refused?.problem ?? null} className="mt-4" />
          <DialogFooter>
            <DialogClose render={<Button type="button" variant="ghost" disabled={saving}>Cancel</Button>} />
            <Button type="submit" loading={saving} disabled={!next || next === name}>Save</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
