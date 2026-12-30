import { useSyncExternalStore } from "react"

/**
 * Which of the sidebar's sections are closed, remembered in the browser. The
 * same tiny store as the side panel's width (side-peek.tsx), for the same
 * reasons. Every section starts open.
 */
export type SidebarSection = "loops" | "chats"

const keyOf = (section: SidebarSection) => `idearadar.sidebar-closed.${section}`
const closed: Partial<Record<SidebarSection, boolean>> = {}
const listeners = new Set<() => void>()

function isOpen(section: SidebarSection): boolean {
  if (closed[section] === undefined) {
    try {
      closed[section] = window.localStorage.getItem(keyOf(section)) === "1"
    } catch {
      closed[section] = false // Storage blocked.
    }
  }
  return !closed[section]
}

function setOpen(section: SidebarSection, open: boolean) {
  closed[section] = !open
  try {
    if (open) window.localStorage.removeItem(keyOf(section))
    else window.localStorage.setItem(keyOf(section), "1")
  } catch {
    // Storage blocked: it still applies for this visit.
  }
  listeners.forEach(l => l())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useSidebarSection(section: SidebarSection) {
  const open = useSyncExternalStore(subscribe, () => isOpen(section), () => true)
  return { open, onOpenChange: (next: boolean) => setOpen(section, next) }
}
