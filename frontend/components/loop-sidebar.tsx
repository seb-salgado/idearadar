"use client"

import { useState } from "react"
import { IconDots, IconPencil, IconPlus, IconSearch, IconTrash } from "@tabler/icons-react"
import type { ChatRecord, Loop, RunRecord } from "@/lib/types"
import { Button } from "@/components/ui/button"
import { MenuItem } from "@/components/ui/menu-item"
import { DropdownMenu, DropdownTrigger, DropdownContent } from "@/components/ui/dropdown"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
} from "@/components/ui/sidebar"
import { SidebarToggle } from "@/components/sidebar-toggle"
import { ThemeToggle } from "@/components/theme-toggle"
import { preloadChat, preloadOn, preloadPalette } from "@/components/lazy-parts"
import { ProblemLine } from "@/components/problem-line"
import { RenameLoopDialog } from "@/components/rename-loop-dialog"
import { RunSpinner } from "@/components/run-steps"
import { fontWeights } from "@/lib/font-weight"
import { KeyCaps } from "@/lib/key-cap"
import { problemOf, type Problem } from "@/lib/refused"
import { useSidebarSection } from "@/lib/sidebar-groups"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** What Delete is about to remove. */
type Deleting = { kind: "loop"; id: number; name: string } | { kind: "chat"; id: number; name: string }

interface LoopSidebarProps {
  /** Null until they're loaded. */
  loops: Loop[] | null
  selectedLoopId: number | null
  chats: ChatRecord[]
  /** The run going now, in any loop. */
  live: RunRecord | null
  /** The saved chat showing, if any. */
  selectedChatId: number | null
  /** A new, empty chat is showing. */
  newChatActive: boolean
  onSelect: (id: number) => void
  onNewChat: () => void
  onSelectChat: (id: number) => void
  onSearch: () => void
  /** These reject when the server refuses. */
  onRenameLoop: (id: number, name: string) => Promise<void>
  onDeleteLoop: (id: number) => Promise<void>
  onDeleteChat: (id: number) => Promise<void>
}

export function LoopSidebar({
  loops, selectedLoopId, chats, live, selectedChatId, newChatActive,
  onSelect, onNewChat, onSelectChat, onSearch, onRenameLoop, onDeleteLoop, onDeleteChat,
}: LoopSidebarProps) {
  // Each loop's and chat's ⋯ (shown on hover) opens its menu (chat 2026-11-02).
  // There is no undo, so Delete asks first.
  const [confirming, setConfirming] = useState<Deleting | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  /** The loop being renamed. Each opening is a new one (`n`), so it starts with
   *  today's name, and it stays while the dialog closes. */
  const [renaming, setRenaming] = useState<{ open: boolean; n: number; id: number; name: string } | null>(null)
  const loopsSection = useSidebarSection("loops")
  const chatsSection = useSidebarSection("chats")

  async function confirmDelete() {
    if (!confirming) return
    setDeleting(true)
    setProblem(null)
    try {
      await (confirming.kind === "chat" ? onDeleteChat : onDeleteLoop)(confirming.id)
      setConfirming(null)
    } catch (err) {
      setProblem(problemOf(err))
    } finally {
      setDeleting(false)
    }
  }

  /** What deleting it does to the run that's going, if it has to do with it. */
  const runs = confirming && (confirming.kind === "chat"
    ? live?.chat?.chat_id === confirming.id && "The run that’s going will continue."
    : live?.loop_id === confirming.id && "The run that’s going is stopped first.")

  return (
    <Sidebar side="left" variant="inset" collapsible="offcanvas" rail>
      <SidebarHeader>
        {/* The collapse toggle sits right of the app name, as in Linear and
            Attio. h-8 matches the rows below; mr-0.5 centres the 32px box
            18px in from the row edge, the axis the rows' ⋯ and badges use.
            While collapsed, the main area shows its own copy (sidebar-toggle). */}
        <div className="flex h-8 items-center justify-between gap-2 pl-1.5">
          {/* Center Trio on the 16px menu icons and align the wordmark with their labels. */}
          <h1
            className={cn(typeClass("title"), "flex min-w-0 items-center gap-1.5")}
            style={{ fontVariationSettings: fontWeights.semibold }}
          >
            <span
              aria-hidden="true"
              className="size-5 shrink-0 bg-current"
              style={{ mask: "url(/icon.svg) center / contain no-repeat" }}
            />
            <span className="truncate">IdeaRadar</span>
          </h1>
          <SidebarToggle className="mr-0.5" />
        </div>
        <SidebarMenu>
          <SidebarMenuItem {...preloadOn(preloadChat)}>
            <SidebarMenuButton icon={IconPlus} isActive={newChatActive} onClick={onNewChat}>
              New
            </SidebarMenuButton>
          </SidebarMenuItem>
          {/* The visible way into the ⌘K palette (chat 2026-10-30). The
              shortcut shows only while the row is hovered or focused, in the
              same caps as the palette's own Esc. */}
          <SidebarMenuItem {...preloadOn(preloadPalette)}>
            <SidebarMenuButton icon={IconSearch} onClick={onSearch} aria-keyshortcuts="Meta+K Control+K">
              Search
            </SidebarMenuButton>
            <SidebarMenuBadge
              aria-hidden="true"
              className="opacity-0 transition-opacity duration-80 group-hover/menu-item:opacity-100 group-focus-within/menu-item:opacity-100"
            >
              <KeyCaps keys="⌘K" />
            </SidebarMenuBadge>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      {/* The open row takes no hover on top of its own fill. The lines that
          show while there's more to scroll run edge to edge, not Fluid's 8px
          short of both sides. */}
      <SidebarContent className="[--scroll-divider-inset:0px] has-[[data-active=true]:hover]:[&_[data-slot=fluid-hover-highlight]]:hidden">
        {/* A new one once the loops are here: it measures its rows before the
            first paint, but rows that come in later only a frame after, which
            showed the chats on top of them. */}
        <SidebarGroup key={loops === null ? "loading" : "loaded"} collapsible {...loopsSection}>
          <SidebarGroupLabel className={cn(typeClass("caption"), "text-muted-foreground")}>Watchlists</SidebarGroupLabel>
          {/* inert: a closed section's rows are only clipped, and Tab would still reach them. */}
          <SidebarMenu inert={!loopsSection.open}>
            {loops === null ? null : loops.length === 0 ? (
              <p className={cn(typeClass("caption"), "p-2 text-muted-foreground")}>
                No watchlists yet. Start one in a chat.
              </p>
            ) : (
              loops.map(loop => (
                <SidebarMenuItem key={loop.id}>
                  {/* Watchlist names align with the section label, without a leading icon. */}
                  <SidebarMenuButton
                    isActive={loop.id === selectedLoopId}
                    aria-describedby={live?.loop_id === loop.id || loop.unread || hasSuggestions(loop) ? `loop-${loop.id}-mark` : undefined}
                    onClick={() => onSelect(loop.id)}
                  >
                    {loop.name}
                  </SidebarMenuButton>
                  <DropdownMenu size="compact">
                    <DropdownTrigger
                      render={
                        <SidebarMenuAction
                          showOnHover
                          aria-label={`More for ${loop.name}`}
                        >
                          <IconDots />
                        </SidebarMenuAction>
                      }
                    />
                    <DropdownContent align="start" className="w-40">
                      <MenuItem
                        index={0}
                        icon={IconPencil}
                        label="Rename watchlist"
                        onSelect={() => setRenaming(prev => ({ open: true, n: (prev?.n ?? 0) + 1, id: loop.id, name: loop.name }))}
                      />
                      <MenuItem
                        index={1}
                        icon={IconTrash}
                        label="Delete watchlist"
                        onSelect={() => { setProblem(null); setConfirming({ kind: "loop", id: loop.id, name: loop.name }) }}
                      />
                    </DropdownContent>
                  </DropdownMenu>
                  <Mark id={`loop-${loop.id}-mark`} running={live?.loop_id === loop.id} unread={loop.unread} suggested={hasSuggestions(loop)} />
                </SidebarMenuItem>
              ))
            )}
          </SidebarMenu>
        </SidebarGroup>

        {/* Beside the loops, not under them: a chat can be about several. It
            waits for the loops, whose rows would push it down the page. */}
        {loops !== null && chats.length > 0 && (
          <SidebarGroup collapsible {...chatsSection}>
            <SidebarGroupLabel className={cn(typeClass("caption"), "text-muted-foreground")}>Chats</SidebarGroupLabel>
            <SidebarMenu inert={!chatsSection.open}>
              {chats.map(chat => (
                <SidebarMenuItem key={chat.id} {...preloadOn(preloadChat)}>
                  <SidebarMenuButton
                    isActive={chat.id === selectedChatId} onClick={() => onSelectChat(chat.id)}
                    aria-describedby={chat.unread ? `chat-${chat.id}-mark` : undefined}
                  >
                    {chat.title}
                  </SidebarMenuButton>
                  <DropdownMenu size="compact">
                    <DropdownTrigger
                      render={
                        <SidebarMenuAction showOnHover aria-label={`More for ${chat.title}`}>
                          <IconDots />
                        </SidebarMenuAction>
                      }
                    />
                    <DropdownContent align="start" className="w-40">
                      <MenuItem
                        index={0}
                        icon={IconTrash}
                        label="Delete chat"
                        onSelect={() => { setProblem(null); setConfirming({ kind: "chat", id: chat.id, name: chat.title }) }}
                      />
                    </DropdownContent>
                  </DropdownMenu>
                  <Mark id={`chat-${chat.id}-mark`} unread={chat.unread} />
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroup>
        )}
      </SidebarContent>

      {/* Theme sits at the bottom, out of the way of the loop's actions in
          the top bar. Its 32px box is centred on the rows' icon
          column (24px in). */}
      <SidebarFooter className="flex-row">
        <ThemeToggle />
      </SidebarFooter>

      <SidebarRail />

      <Dialog open={confirming !== null} onOpenChange={open => { if (!open && !deleting) setConfirming(null) }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{confirming?.kind === "chat" ? "Delete this chat?" : `Delete ${confirming?.name}?`}</DialogTitle>
            <DialogDescription>
              {runs && `${runs} `}
              {confirming?.kind === "chat"
                ? "The watchlists it started or changed stay as they are. This can’t be undone."
                : "Its findings, reviews and runs are deleted with it. Your ratings are kept. This can’t be undone."}
            </DialogDescription>
          </DialogHeader>
          <ProblemLine problem={problem} />
          <DialogFooter>
            <DialogClose render={<Button variant="ghost" disabled={deleting}>Cancel</Button>} />
            <Button variant="destructive" loading={deleting} onClick={confirmDelete}>Delete</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {renaming && (
        <RenameLoopDialog
          key={renaming.n} open={renaming.open} name={renaming.name}
          others={(loops ?? []).filter(l => l.id !== renaming.id)}
          onClose={() => setRenaming(prev => prev && { ...prev, open: false })}
          onRename={name => onRenameLoop(renaming.id, name)}
        />
      )}
    </Sidebar>
  )
}

/** The agent suggests apps that haven't been answered. */
const hasSuggestions = (loop: Loop) => Array.isArray(loop.agent_state.apps_to_try_next) && loop.agent_state.apps_to_try_next.length > 0

/** At the end of a row: a run is going, results came in since it was opened, or
 *  there are apps to answer. That last dot is hollow, since opening the row
 *  doesn't clear it. The row's button is described by it. */
function Mark({ id, running = false, unread, suggested = false }: { id: string; running?: boolean; unread: boolean; suggested?: boolean }) {
  if (!running && !unread && !suggested) return null
  return (
    <SidebarMenuBadge>
      <span id={id} className="sr-only">{running ? "Running" : unread ? "New results" : "Apps to add"}</span>
      {running ? <RunSpinner /> : <span aria-hidden className={cn("size-2 rounded-full", unread ? "bg-[var(--fluid-accent)]" : "border-[1.5px] border-[var(--fluid-accent)]")} />}
    </SidebarMenuBadge>
  )
}
