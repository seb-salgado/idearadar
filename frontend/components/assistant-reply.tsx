"use client"

import { AssistantLine } from "@/components/chat-lines"
import { ThinkingIndicator } from "@/components/ui/thinking-indicator"
import { plural } from "@/lib/format"
import { typeClass } from "@/lib/type-scale"
import type { Turn } from "@/lib/types"
import { cn } from "@/lib/utils"

// No icons on these lines: the shimmer says it's working, "Searched" that it's
// done, and the text stays put from one to the next.
const LINE = cn(typeClass("body"), "text-muted-foreground")

export function SearchedLine({ apps }: { apps: number }) {
  return <div className={LINE}>Searched the App Store, {plural(apps, "app")} checked</div>
}

/** What the assistant said: that it's on its way, its words, or why there are
 *  none. Its cards and choices go after it. */
export function AssistantReply({ turn }: { turn: Extract<Turn, { role: "assistant" }> }) {
  return (
    <>
      {!!turn.searched_apps && <SearchedLine apps={turn.searched_apps} />}
      {/* An old failed reply has its reason as its text too. */}
      {turn.text && turn.text !== turn.error?.message && <AssistantLine>{turn.text.split("\n\n")}</AssistantLine>}
      {turn.status === "pending" && (
        <ThinkingIndicator showIcon={false} label={turn.doing} size="default" className="p-0" />
      )}
      {turn.status === "failed" && <AssistantLine muted>{[turn.error?.message ?? "Something went wrong."]}</AssistantLine>}
    </>
  )
}
