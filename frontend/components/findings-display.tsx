"use client"

import { useState, useSyncExternalStore } from "react"
import { IconArrowBackUp, IconChartBarPopular, IconDeviceMobile, IconLayoutRows } from "@tabler/icons-react"
import { Button } from "@/components/ui/button"
import { TOOLBAR_BUTTON } from "@/components/ui/data-table"
import { MenuItem } from "@/components/ui/menu-item"
import {
  DropdownMenu,
  DropdownTrigger,
  DropdownContent,
  DropdownLabel,
  DropdownSeparator,
} from "@/components/ui/dropdown"
import type { IconComponent } from "@/lib/icon-context"
import {
  DEFAULT_DISPLAY,
  DISPLAY_STORAGE_KEY,
  GROUP_BYS,
  isDefaultDisplay,
  parseDisplay,
  type DisplayOptions,
  type GroupBy,
} from "@/lib/findings-display"

// ---------------------------------------------------------------------------
// useDisplayOptions — the settings, remembered in the browser
// ---------------------------------------------------------------------------

/*
 * A tiny store outside React, read with useSyncExternalStore — React's hook
 * for subscribing to state that lives somewhere else. It beats useState plus
 * an effect on two counts:
 *
 * - The page is rendered on the server first, where there is no
 *   localStorage. `getServerSnapshot` hands React the default for that pass
 *   and for hydration, then React re-renders with the saved value. Reading
 *   localStorage straight into useState would make the first browser render
 *   disagree with the server's HTML (a hydration mismatch).
 * - Loading in an effect means calling setState inside it, which this
 *   project's lint rule (react-hooks/set-state-in-effect) rejects.
 *
 * `current` is the truth for the session; localStorage is only where it is
 * kept between visits. So if storage is blocked (some private modes), the
 * settings still change — they just aren't remembered.
 */
let current: DisplayOptions | null = null
const listeners = new Set<() => void>()

function getSnapshot(): DisplayOptions {
  if (current === null) {
    let raw: string | null = null
    try {
      raw = window.localStorage.getItem(DISPLAY_STORAGE_KEY)
    } catch {
      // Storage blocked: fall through to the defaults.
    }
    current = parseDisplay(raw)
  }
  return current
}

function getServerSnapshot(): DisplayOptions {
  return DEFAULT_DISPLAY
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function setDisplay(next: DisplayOptions) {
  current = next
  try {
    // At the default, forget the key rather than saving a copy of it, so a
    // later change to DEFAULT_DISPLAY reaches everyone who pressed Reset.
    if (isDefaultDisplay(next)) window.localStorage.removeItem(DISPLAY_STORAGE_KEY)
    else window.localStorage.setItem(DISPLAY_STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Storage blocked: the change still applies for this visit.
  }
  listeners.forEach(l => l())
}

export function useDisplayOptions(): [DisplayOptions, (next: DisplayOptions) => void] {
  return [useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot), setDisplay]
}

// ---------------------------------------------------------------------------
// DisplayMenu — how the table is grouped. Which columns show, their order and
// wrapping are DataTable's own Columns menu (chat 2026-11-23).
// ---------------------------------------------------------------------------

/** The same icons the side panel uses for these properties, so each concept
 *  has one icon everywhere. */
const GROUP_ICONS: Record<GroupBy, IconComponent> = { score: IconChartBarPopular, app: IconDeviceMobile }

export function DisplayMenu({
  value, onChange,
}: {
  value: DisplayOptions
  onChange: (next: DisplayOptions) => void
}) {
  const [open, setOpen] = useState(false)
  const groupIndex = GROUP_BYS.findIndex(g => g.value === value.groupBy)

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownTrigger
        render={
          // The box of Filter and Columns on either side.
          <Button variant="ghost" leadingIcon={IconLayoutRows} active={open} className={TOOLBAR_BUTTON}>
            Group
          </Button>
        }
      />
      <DropdownContent align="start" checkedIndex={groupIndex} className="w-52">
        <DropdownLabel>Group by</DropdownLabel>
        {GROUP_BYS.map((g, n) => (
          <MenuItem
            key={g.value}
            index={n}
            icon={GROUP_ICONS[g.value]}
            label={g.label}
            checked={value.groupBy === g.value}
            onSelect={() => onChange({ ...value, groupBy: g.value })}
          />
        ))}
        {!isDefaultDisplay(value) && (
          <>
            <DropdownSeparator />
            <MenuItem
              index={GROUP_BYS.length}
              icon={IconArrowBackUp}
              label="Reset"
              onSelect={() => onChange(DEFAULT_DISPLAY)}
            />
          </>
        )}
      </DropdownContent>
    </DropdownMenu>
  )
}
