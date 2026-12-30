"use client"

import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { hear } from "@/lib/chat-turns"
import { ChatContext } from "@/lib/chat-context"
import type { Turn } from "@/lib/types"

/** Around everything in one chat. Its buttons only move the cursor while this
 *  chat is open, and are off while it's `blocked`. */
export function ChatScope({ id, blocked, children }: {
  id: number | string | null
  blocked: boolean
  children: ReactNode
}) {
  const open = useRef<number | string | null>(null)
  useLayoutEffect(() => {
    open.current = id
    return () => { open.current = null }
  }, [id])
  const value = useMemo(() => ({ open: () => open.current, blocked }), [blocked])
  return <ChatContext value={value}>{children}</ChatContext>
}

/** Says each reply and result once to a screen reader, when it comes in while
 *  the chat is open. One in each chat, with the chat's id as its key. */
export function ChatAnnouncer({ turns, resultWords }: {
  /** Null until the chat is loaded, so what was said before isn't read out. */
  turns: Turn[] | null
  /** What the result of a run says (textOf). Null while that isn't known. */
  resultWords: (runId: string) => string | null
}) {
  const [state, setState] = useState<{ heard: ReadonlySet<string> | null; words: string; n: number }>({ heard: null, words: "", n: 0 })
  const next = turns && hear(state.heard, turns, resultWords)
  if (next) setState({ ...next, n: state.n + 1 })
  // The same words twice are still two messages, so each is a new element.
  return <div role="status" className="sr-only">{state.words && <p key={state.n}>{state.words}</p>}</div>
}
