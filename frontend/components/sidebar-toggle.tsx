"use client"

import { SidebarTrigger, useSidebar } from "@/components/ui/sidebar"
import { cn } from "@/lib/utils"

/** The collapse toggle, one size wherever it shows: a 32px box around the
 *  16px panel glyph, the same as the sidebar rows' icons. Not icon-compact,
 *  whose 14px glyph looks too small beside them. */
export function SidebarToggle({ className }: { className?: string }) {
  return <SidebarTrigger className={cn("size-8 shrink-0", className)} />
}

/**
 * The toggle normally lives in the sidebar's header, right of "IdeaRadar"
 * (where Linear and Attio put it). Once the sidebar is closed that copy is
 * off-screen, so this one stands in at the top-left of the main area, and
 * only then. On a phone the sidebar is a sheet that starts closed, so the
 * toggle shows whenever the sheet is.
 */
export function CollapsedSidebarToggle({ className }: { className?: string }) {
  const { state, isMobile, openMobile } = useSidebar()
  const closed = isMobile ? !openMobile : state === "collapsed"
  if (!closed) return null
  return <SidebarToggle className={className} />
}
