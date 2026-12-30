"use client"

import { MotionConfig } from "motion/react"
import type { ReactNode } from "react"

/** Honors the OS "reduce motion" setting for every Motion animation: transforms
 *  and layout animations drop, opacity and color fades stay. A client
 *  component so the server layout can wrap the app in it. */
export function MotionProvider({ children }: { children: ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>
}
