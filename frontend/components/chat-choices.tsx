"use client"

import type { ReactNode } from "react"
import { ProblemLine } from "@/components/problem-line"
import { Button } from "@/components/ui/button"
import { useAction } from "@/lib/use-action"
import { priced } from "@/lib/limits"
import type { Choice } from "@/lib/types"

type Choose = (choice: Choice) => Promise<unknown> | void

/** Answers to a question, right above the message box. */
export function Answers({ choices, onChoose }: { choices: Choice[]; onChoose: Choose }) {
  const { busy, problem, act, off } = useAction()
  if (!choices.length) return null
  return (
    <div className="flex flex-col gap-3 pb-3">
      <ProblemLine problem={problem} />
      <div role="group" aria-label="Answers" className="flex flex-wrap gap-2">
        {choices.map(c => (
          <Button
            key={c.action_id} variant="tertiary" loading={busy === c.action_id} disabled={off}
            onClick={() => act(c.action_id, () => onChoose(c))}
          >
            {c.label}
          </Button>
        ))}
      </div>
    </div>
  )
}

/** What can be done next, under a message. The first button is the main one. */
export function Choices({ choices, first, quiet = false, onChoose, onOpenLoop }: {
  choices: Choice[]
  /** None of them is the page's main button. */
  quiet?: boolean
  /** A button that only goes somewhere, before the rest. */
  first?: ReactNode
  onChoose: Choose
  onOpenLoop?: (loopId: number) => void
}) {
  const { busy, problem, act, off } = useAction()
  if (!first && !choices.length) return null
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-2">
        {first}
        {choices.map((c, i) => (
          <Button
            key={c.action_id} size="compact" variant={first || quiet || i ? "secondary" : "primary"}
            loading={busy === c.action_id} disabled={off} onClick={() => act(c.action_id, () => onChoose(c))}
          >
            {priced(c.label, c.price_usd)}
          </Button>
        ))}
      </div>
      <ProblemLine problem={problem} onOpenLoop={onOpenLoop} />
    </div>
  )
}
