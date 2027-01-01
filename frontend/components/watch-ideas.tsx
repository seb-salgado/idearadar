"use client"

import { useState } from "react"
import { motion } from "motion/react"
import { AppIcon } from "@/components/app-icon"
import { Button } from "@/components/ui/button"
import { spring } from "@/lib/springs"
import { tagsFor, type WatchIdea } from "@/lib/watch-ideas"

/** Tags under the message box that write the message: a kind of app, then as many
 *  of its apps as you like. The ones in the message are lit, and a tap takes one
 *  out of both the message and the row. An empty message starts
 *  over, with every tag back. */
export function WatchIdeas({ ideas, draft, onPreview, onPick }: {
  /** The app's own when left out. */
  ideas?: WatchIdea[]
  draft: string
  onPreview: (message: string | null) => void
  onPick: (message: string) => void
}) {
  const [gone, setGone] = useState<string[]>([])
  const { idea, tags } = tagsFor(draft, ideas)
  if (!idea && gone.length) setGone([])
  return (
    // The first tags are simply there. The ones a tap brings fade in.
    <motion.div
      key={idea} initial={idea ? { opacity: 0 } : false} animate={{ opacity: 1 }} transition={spring.moderate}
      role="group" aria-label="Suggestions" className="flex flex-wrap justify-center gap-2"
    >
      {tags.filter(t => t.picked || !gone.includes(t.label)).map(({ label, text, picked, app }) => (
        <Button
          key={label} variant="tertiary" size="compact" active={picked} aria-pressed={picked}
          // The cursor stays in the message box, whose edge would blink without it.
          onMouseDown={e => e.preventDefault()}
          onMouseEnter={() => onPreview(text || null)} onMouseLeave={() => onPreview(null)}
          onFocus={() => onPreview(text || null)} onBlur={() => onPreview(null)}
          onClick={() => {
            onPreview(null)
            if (picked) setGone([...gone, label])
            onPick(text)
          }}
        >
          {app ? (
            <span className="flex items-center gap-1.5">
              <AppIcon appId={app.id} appName={app.name} decorative className="-ml-1 size-5" />
              {label}
            </span>
          ) : label}
        </Button>
      ))}
    </motion.div>
  )
}
