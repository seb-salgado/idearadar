"use client"

import { useEffect, useRef, useState, type ReactNode } from "react"
import { IconDots, IconList, IconTrash, IconArrowBackUp } from "@tabler/icons-react"
import { AddApp } from "@/components/add-app"
import { AppIcon } from "@/components/app-icon"
import { FluidHoverHighlight } from "@/components/fluid-hover-highlight"
import { SectionTitle } from "@/components/section-title"
import { Button } from "@/components/ui/button"
import { DropdownContent, DropdownMenu, DropdownTrigger } from "@/components/ui/dropdown"
import { MenuItem } from "@/components/ui/menu-item"
import { Separator } from "@/components/ui/separator"
import { Tooltip } from "@/components/ui/tooltip"
import { useFluidHover, useRegisterFluidHoverItem } from "@/hooks/use-fluid-hover"
import { addApp, removeApp, restoreApp, undoAppChange } from "@/lib/api"
import { focusRingInset } from "@/lib/focus-ring"
import { isOver, neverRead } from "@/lib/run-text"
import { shortAppName } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import type { Activity, ActivityApp, AppChange, Loop, RunRecord, StoreApp } from "@/lib/types"
import { cn } from "@/lib/utils"

/**
 * The Activity tab's side panel: the loop's settings, with its apps as the first
 * of them, then the agent's picks and the removed apps. Apps are icon and name
 * only, with what you can do to each.
 */

const muted = cn(typeClass("body"), "text-muted-foreground")

export const DID: Record<AppChange["what"], string> = {
  added: "added", restored: "brought back", removed: "removed", declined: "declined",
}

/** What just changed, for Undo. */
type Last = Pick<AppChange, "id" | "what" | "app_id" | "app_name">

export function ActivityApps({ loopId, activity, hasBeenRead, lastOutcome, run, onChanged, onShowApp, suggestions, children }: {
  loopId: number
  /** By app id. */
  hasBeenRead: Loop["has_been_read"]
  lastOutcome: Loop["last_outcome"]
  /** This loop's run, while it's going. */
  run: RunRecord | null
  activity: Activity
  /** Reloads `activity`. Settles once the new one is on screen. */
  onChanged: () => Promise<void>
  onShowApp: (appId: string) => void
  /** The suggested apps, right under the ones it has. */
  suggestions: ReactNode
  /** The rest of the settings, under the apps. */
  children: ReactNode
}) {
  const { apps, removed, app_limit: limit } = activity
  const [last, setLast] = useState<Last | null>(null)
  const busy = useRef(false)
  const list = useRef<HTMLUListElement>(null)
  const hover = useFluidHover(list, { axis: "xy" })
  const full = apps.length >= limit
  /** Why the loop has read none of its reviews, or null when it has. The run
   *  that's going may have got to it since the loops were loaded. */
  const unreadWords = (id: string) => {
    if (hasBeenRead[id] !== false) return null
    const now = run?.apps.find(a => a.app_id === id)?.state
    return neverRead(now && isOver(now) ? now : lastOutcome?.[id]?.state)
  }

  // One at a time: a second click on the same button would act on a list that
  // is about to change. A refused change (a run just filled the loop's last
  // place, say) reloads too, so the screen shows why.
  async function act(change: () => Promise<number | null>, done: Omit<Last, "id"> | null) {
    if (busy.current) return
    busy.current = true
    let id: number | null = null
    try {
      id = await change()
    } catch (err) {
      console.error("Changing the loop's apps failed", err)
    }
    await onChanged()
    setLast(id !== null && done ? { ...done, id } : null)
    busy.current = false
  }

  const add = (app: Pick<StoreApp, "id" | "name">) => act(() => addApp(loopId, app.id, app.name), {
    what: removed.some(r => r.app_id === app.id) ? "restored" : "added", app_id: app.id, app_name: app.name,
  })

  return (
    <>
      <SectionTitle>Settings</SectionTitle>
      <div className="mt-3 flex min-h-7 items-center justify-between gap-2">
        <SectionTitle as="h4" count={apps.length}>Apps</SectionTitle>
        <AddApp listed={apps} disabled={full} trigger={apps.length ? "icon" : "primary"} onAdd={add} />
      </div>
      {full && <p className={cn(muted, "mt-2")}>{limit} apps is the most a watchlist can hold.</p>}
      <LastChange
        last={last} inRun={last?.what === "removed" && !!run?.apps.some(a => a.app_id === last.app_id)}
        onUndo={id => act(() => undoAppChange(loopId, id), null)}
      />
      {apps.length === 0 ? <p className={cn(muted, "mt-2")}>No apps yet</p> : (
        <ul
          ref={list} {...hover.handlers}
          className="relative -mx-2 mt-2 grid grid-cols-[minmax(0,1fr)] gap-x-4 @md:grid-cols-2 @4xl:grid-cols-[minmax(0,1fr)]"
        >
          <FluidHoverHighlight hover={hover} className="rounded-lg" />
          {apps.map((app, i) => (
            <AppRow
              key={app.app_id} app={app} unread={unreadWords(app.app_id)} index={i} registerItem={hover.registerItem}
              onOpen={() => onShowApp(app.app_id)}
              onRemove={() => act(() => removeApp(loopId, app.app_id), { what: "removed", app_id: app.app_id, app_name: app.name })}
            />
          ))}
        </ul>
      )}

      {suggestions}

      {children}

      {removed.length > 0 && (
        <>
          <Separator data-divider="inset" className="my-5" />
          <SectionTitle count={removed.length}>Removed</SectionTitle>
          <ul className="-mx-2 mt-2">
            {removed.map(app => (
              <li key={app.app_id} className={row}>
                <div className={appBox}><AppName app={app} /></div>
                <RowMenu appName={app.name}>
                  <MenuItem
                    index={0} icon={IconArrowBackUp} label="Bring back" disabled={full}
                    onSelect={() => act(() => restoreApp(loopId, app.app_id), { what: "restored", app_id: app.app_id, app_name: app.name })}
                  />
                </RowMenu>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}

// ── Rows ─────────────────────────────────────────────────────────────────────

const row = "group/app relative flex min-w-0 items-center"

const appBox = "flex min-h-9 min-w-0 flex-1 items-center gap-3 rounded-lg px-2 text-left"

function AppName({ app, unread }: { app: ActivityApp; unread?: string | null }) {
  return (
    <>
      <AppIcon appId={app.app_id} appName={app.name} decorative className="size-5" />
      {/* A name stops short of the "…", so a long one isn't under it. The words
          after a name give their place to it instead, and keep clear of it on a
          touch screen, where it always shows. */}
      <span className={cn(typeClass("subtitle"), "min-w-0 flex-1 truncate", !unread && "mr-5")}>{shortAppName(app.name)}</span>
      {unread && (
        <span
          className={cn(
            muted, "shrink-0 transition-opacity duration-80 [@media(hover:none)]:mr-7",
            "[@media(hover:hover)]:group-hover/app:opacity-0 [@media(hover:hover)]:group-has-focus-visible/app:opacity-0 [@media(hover:hover)]:group-has-aria-expanded/app:opacity-0",
          )}
        >
          {unread}
        </span>
      )}
    </>
  )
}

/** An app with findings opens them in the Findings tab. */
function AppRow({ app, unread, index, registerItem, onOpen, onRemove }: {
  app: ActivityApp
  /** Why the loop has read none of its reviews. */
  unread: string | null
  index: number
  registerItem: (index: number, element: HTMLElement | null) => void
  onOpen: () => void
  onRemove: () => void
}) {
  const ref = useRef<HTMLButtonElement>(null)
  const linked = app.findings > 0
  useRegisterFluidHoverItem(linked ? registerItem : undefined, index, ref)
  return (
    <li className={row}>
      {linked ? (
        <button ref={ref} type="button" onClick={onOpen} className={cn(appBox, focusRingInset, "relative cursor-pointer")}>
          <AppName app={app} unread={unread} />
          <span className="sr-only">. Show its findings</span>
        </button>
      ) : <div className={appBox}><AppName app={app} unread={unread} /></div>}
      <RowMenu appName={app.name}>
        {linked && <MenuItem index={0} icon={IconList} label="Show its findings" onSelect={onOpen} />}
        <MenuItem index={linked ? 1 : 0} icon={IconTrash} label="Remove from watchlist" onSelect={onRemove} />
      </RowMenu>
    </li>
  )
}

// Only opacity, so the button keeps its place and the keyboard still reaches
// it. A touch screen has no hover to reveal it with, so there it stays.
const onRowHover = cn(
  "absolute right-1 opacity-0 transition-[color,opacity] duration-80 group-hover/app:opacity-100 group-has-focus-visible/app:opacity-100",
  "aria-expanded:opacity-100 [@media(hover:none)]:opacity-100",
)

/** The "…" button over the end of an app's row, with whatever it can do. Shown
 *  while the row is pointed at or focused, and while its menu is open. */
function RowMenu({ appName, children }: { appName: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const label = `Options for ${shortAppName(appName)}`
  return (
    <DropdownMenu open={open} onOpenChange={setOpen} size="compact">
      <Tooltip content={label} side="left" forceOpen={open ? false : undefined}>
        <DropdownTrigger
          render={
            <Button variant="ghost" size="icon-compact" active={open} aria-label={label} className={onRowHover}>
              <IconDots strokeWidth={1.75} />
            </Button>
          }
        />
      </Tooltip>
      <DropdownContent align="end" className="w-48">{children}</DropdownContent>
    </DropdownMenu>
  )
}

// ── Undoing ────────────────────────────────────────────────────────────────────

/** What just changed, and Undo. The button that made the change is often gone
 *  by now, so the keyboard moves here instead of dropping to the page. */
function LastChange({ last, inRun, onUndo }: {
  last: Last | null
  /** The run that's going reads the app that was just removed. */
  inRun: boolean
  onUndo: (id: number) => void
}) {
  const button = useRef<HTMLButtonElement>(null)
  const line = useRef<HTMLDivElement>(null)
  const id = last?.id
  useEffect(() => {
    if (id && document.activeElement === document.body) button.current?.focus({ preventScroll: true })
  }, [id])
  return (
    <div ref={line} role="status" tabIndex={-1} className="outline-none">
      {last && (
        <div className="mt-2 flex items-center justify-between gap-3 rounded-lg bg-hover py-1 pl-3 pr-1">
          <span className={cn(typeClass("body"), "min-w-0 truncate")}>You {DID[last.what]} {shortAppName(last.app_name)}</span>
          <Button ref={button} variant="ghost" size="compact" onClick={() => {
            onUndo(last.id)
            line.current?.focus({ preventScroll: true })
          }}>
            Undo
          </Button>
        </div>
      )}
      {inRun && <p className={cn(muted, "mt-2")}>This run still includes it. The next one won&rsquo;t.</p>}
    </div>
  )
}
