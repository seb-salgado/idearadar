"use client"

import { useEffect, useSyncExternalStore } from "react"
import { createPortal } from "react-dom"
import { AnimatePresence, motion } from "motion/react"
import { IconBrandGithub, IconX } from "@tabler/icons-react"
import { Button } from "@/components/ui/button"
import { REPO_URL } from "@/lib/demo/config"
import { demoNotice, hideDemoNotice } from "@/lib/demo/notice"
import { spring } from "@/lib/springs"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

const SHOWN_MS = 7000
const never = () => () => {}

/** What the demo says when something would need the real app: a run, or a change
 *  to a watchlist. */
export function DemoNotice() {
  const press = useSyncExternalStore(demoNotice.subscribe, demoNotice.get, () => 0)
  const onPage = useSyncExternalStore(never, () => true, () => false)
  useEffect(() => {
    if (!press) return
    const timer = setTimeout(hideDemoNotice, SHOWN_MS)
    return () => clearTimeout(timer)
  }, [press])
  // Beside the app, not in it: an open dialog hides the app from screen readers.
  return onPage && createPortal(
    <div role="status" className="pointer-events-none fixed inset-x-4 bottom-4 z-[100] flex justify-center">
      <AnimatePresence>
        {press > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 8 }} transition={spring.moderate}
            className="pointer-events-auto flex items-center gap-3 rounded-xl bg-surface-3 py-2 pl-4 pr-2 shadow-surface-3"
          >
            <p className={cn(typeClass("body"), "text-pretty")}>This is a demo. You can run the full version yourself.</p>
            <Button
              variant="secondary" size="compact" leadingIcon={IconBrandGithub} render={<a href={REPO_URL} target="_blank" rel="noreferrer" />}
              nativeButton={false}
            >
              View on GitHub
            </Button>
            <Button variant="ghost" size="icon-compact" aria-label="Close" onClick={hideDemoNotice}><IconX /></Button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>,
    document.body,
  )
}
