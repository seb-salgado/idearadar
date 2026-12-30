"use client"

import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { fetchChats, fetchLoops, fetchLoopRuns } from "@/lib/api"
import { recordingsOf, type Recording } from "@/lib/demo/server"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** The demo's suggestions: a recorded chat each. A tap writes its first message,
 *  and sending that plays it. */
export function DemoIdeas({ draft, onPreview, onPick }: {
  draft: string
  onPreview: (message: string | null) => void
  onPick: (message: string) => void
}) {
  const [recordings, setRecordings] = useState<Recording[]>([])
  useEffect(() => {
    Promise.all([fetchChats(), fetchLoops().then(loops => Promise.all(loops.map(l => fetchLoopRuns(l.id))))])
      // Not the ones being played now.
      .then(([chats, runs]) => setRecordings(recordingsOf(chats.filter(c => !c.recorded), runs.flat())))
      .catch(() => {})
  }, [])
  if (!recordings.length) return null
  return (
    <div className="flex flex-col items-center gap-3">
      <p className={cn(typeClass("body"), "text-muted-foreground")}>Play a recorded chat</p>
      <div role="group" aria-label="Recorded chats" className="flex flex-wrap justify-center gap-2">
        {recordings.map(({ prompt, label }) => (
          <Button
            key={prompt} variant="tertiary" size="compact" active={draft === prompt} aria-pressed={draft === prompt}
            onMouseEnter={() => onPreview(prompt)} onMouseLeave={() => onPreview(null)}
            onFocus={() => onPreview(prompt)} onBlur={() => onPreview(null)}
            onClick={() => { onPreview(null); onPick(draft === prompt ? "" : prompt) }}
          >
            {label}
          </Button>
        ))}
      </div>
    </div>
  )
}
