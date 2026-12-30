"use client"

import type { ReactNode } from "react"
import { ChatMessage } from "@/components/ui/chat-message"
import { StarRange } from "@/components/star-range"
import { cn } from "@/lib/utils"

/** What the user said, or the words of the button they pressed. */
export function UserLine({ children }: { children: string }) {
  return <ChatMessage from="user" className="[&>div]:bg-chat-bubble">{children}</ChatMessage>
}

/** The assistant's words. Its paragraphs are as far apart as its other lines. */
export function AssistantLine({ muted, children }: { muted?: boolean; children: ReactNode[] }) {
  return (
    <ChatMessage from="assistant" className={cn("max-w-130 [&>div]:py-0", muted && "[&>div]:text-muted-foreground")}>
      {children.map((p, i) => <span key={i} className="block not-first:mt-3">{typeof p === "string" ? withStars(p) : p}</span>)}
    </ChatMessage>
  )
}

/** Text with each "1–3★" or "1★" in it drawn with the app's own star. */
export function withStars(text: string): ReactNode {
  const parts = text.split(/(\d(?:–\d)?)★/)
  return parts.length === 1 ? text : parts.map((part, i) => (i % 2 ? <StarRange key={i} min={+part[0]} max={+part.at(-1)!} /> : part))
}
