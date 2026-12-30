"use client"

import { useCallback, useContext, useRef, useState } from "react"
import { flushSync } from "react-dom"
import { ChatContext } from "@/lib/chat-context"
import { focusAfter } from "@/lib/focus-after"
import { problemOf, type Problem } from "@/lib/refused"

/** The chat's message box, which gets the cursor back after an answer. */
export const COMPOSER_ID = "chat-composer"

/**
 * A button that asks the server for something: which one is on its way, and
 * what was wrong when it was refused. One at a time.
 *
 * Once it worked, the cursor goes to the message box, since the button is gone.
 * When it didn't, it goes back to the button, which was off while it waited.
 * An answer that comes in after another chat was opened moves nothing.
 * `off`: no button can be pressed now, this one or another in the same chat.
 */
export function useAction() {
  const { open, blocked } = useContext(ChatContext)
  const [busy, setBusy] = useState<string | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const going = useRef(false)

  const act = useCallback(async (id: string, what: () => Promise<unknown> | void, toComposer = true) => {
    if (going.current) return
    going.current = true
    const from = document.activeElement
    const asked = open()
    setBusy(id)
    setProblem(null)
    let worked = true
    try {
      await what()
    } catch (err) {
      worked = false
      if (open() === asked) setProblem(problemOf(err))
    } finally {
      going.current = false
      flushSync(() => setBusy(null))
    }
    // After the button is back on.
    requestAnimationFrame(() => {
      const next = focusAfter({
        sameChat: open() === asked, worked, toComposer, from, now: document.activeElement, body: document.body,
        composer: asked === null ? null : document.getElementById(COMPOSER_ID),
      })
      if (next instanceof HTMLElement) next.focus({ preventScroll: true })
    })
  }, [open])

  return { busy, problem, act, off: busy !== null || blocked }
}
