"use client"

import { useTheme } from "next-themes"
import { IconMoon, IconSun } from "@tabler/icons-react"
import { Button } from "@/components/ui/button"
import { Tooltip } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

/** Light/dark switch. Lives in the sidebar's footer (chat 2026-12-17): the
 *  top bar's right side is kept for the loop's own actions. */
export function ThemeToggle({ className }: { className?: string }) {
  const { resolvedTheme, setTheme } = useTheme()

  // The server can't know the theme, but next-themes knows it on the
  // client's first render, so anything branching on resolvedTheme would
  // mismatch at hydration. Both icons render and the `dark` class on <html>
  // (set before paint by next-themes) picks one, so the markup is identical.
  const isDark = resolvedTheme === "dark"
  const label = "Switch light or dark theme"

  return (
    <Tooltip content={label} side="top">
      <Button
        variant="ghost"
        size="icon"
        aria-label={label}
        onClick={() => setTheme(isDark ? "light" : "dark")}
        className={cn("size-8 shrink-0", className)}
      >
        <IconSun strokeWidth={1.75} className="dark:hidden" />
        <IconMoon strokeWidth={1.75} className="hidden dark:block" />
      </Button>
    </Tooltip>
  )
}
