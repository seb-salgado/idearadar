"use client"

import { useEffect, useState } from "react"
import { IconPlus } from "@tabler/icons-react"
import { AppIcon } from "@/components/app-icon"
import { PlusButton } from "@/components/plus-button"
import { Button } from "@/components/ui/button"
import { DropdownContent, DropdownMenu, DropdownSearch, DropdownTrigger } from "@/components/ui/dropdown"
import { MenuItem } from "@/components/ui/menu-item"
import { Tooltip } from "@/components/ui/tooltip"
import { searchAppStore } from "@/lib/api"
import { seedIconCache } from "@/lib/app-icons"
import { typeClass } from "@/lib/type-scale"
import type { ActivityApp, StoreApp } from "@/lib/types"
import { cn } from "@/lib/utils"

const SEARCH_DELAY_MS = 250

// A loop's name can be long, and the app's own name matters more.
const shortDetail = "[&>span:last-child]:max-w-28 [&>span:last-child]:truncate [&>span:last-child]:py-[0.25em]"

/** Add app and its App Store search. A quiet plus (`icon`), except in a loop
 *  with no apps, where adding one is the thing to do (`primary`). `labelled` is
 *  the New loop dialog's, which stays the same button however many are picked.
 *  `chip` is a plus in the row of apps, on the chat's card. */
export function AddApp({ listed, disabled, trigger, detailOf, onAdd }: {
  listed: Pick<ActivityApp, "app_id">[]
  disabled: boolean
  trigger: "primary" | "icon" | "labelled" | "chip"
  /** Said after an app's name in the results. */
  detailOf?: (app: StoreApp) => string | undefined
  onAdd: (app: StoreApp) => void
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  // What the last finished search found, and for which words. Null: it failed.
  const [found, setFound] = useState<{ query: string; apps: StoreApp[] | null }>({ query: "", apps: [] })
  const words = query.trim()

  useEffect(() => {
    if (!words) return
    const search = new AbortController()
    const wait = setTimeout(() => {
      searchAppStore(words, search.signal)
        .then(apps => {
          seedIconCache(Object.fromEntries(apps.map(a => [a.id, a.icon_url])))
          setFound({ query: words, apps })
        })
        .catch(() => { if (!search.signal.aborted) setFound({ query: words, apps: null }) })
    }, SEARCH_DELAY_MS)
    return () => { clearTimeout(wait); search.abort() }
  }, [words])

  // Earlier results stay up while the next ones load, so the menu doesn't blink.
  const shown = words ? (found.apps ?? []).filter(a => !listed.some(l => l.app_id === a.id)) : []
  const message = found.query !== words ? "Searching…"
    : found.apps === null ? "The App Store didn’t respond"
    : `No other app found for “${words}”`

  return (
    <DropdownMenu open={open} onOpenChange={setOpen} disabled={disabled}>
      {trigger === "primary" || trigger === "labelled" ? (
        <DropdownTrigger render={<Button variant={trigger === "primary" ? "primary" : "secondary"} size="compact" leadingIcon={IconPlus} disabled={disabled}>Add app</Button>} />
      ) : (
        <Tooltip content="Add app" hoverable={false} side={trigger === "chip" ? "top" : "left"} forceOpen={open ? false : undefined}>
          <DropdownTrigger render={<PlusButton label="Add app" chip={trigger === "chip"} active={open} disabled={disabled} />} />
        </Tooltip>
      )}
      <DropdownContent align={trigger === "labelled" || trigger === "chip" ? "start" : "end"} className="w-72">
        {/* Only the field until something is typed: no line under it, and no hint
            that says what the button and the field do. */}
        <DropdownSearch
          value={query} onValueChange={setQuery} placeholder="App name" aria-label="Find an app by name"
          className={words ? undefined : "-mb-1 border-b-0"}
        />
        {shown.length > 0 ? shown.map((app, i) => (
          <MenuItem
            key={app.id}
            index={i}
            label={app.name}
            leading={<AppIcon appId={app.id} appName={app.name} decorative className="size-5" />}
            detail={detailOf?.(app)}
            className={detailOf?.(app) ? shortDetail : undefined}
            onSelect={() => onAdd(app)}
          />
        )) : words && <p role="status" className={cn(typeClass("body"), "px-3 py-2 text-muted-foreground")}>{message}</p>}
      </DropdownContent>
    </DropdownMenu>
  )
}
