"use client"

import { useState, useEffect, useCallback, useMemo, useRef } from "react"
import { usePathname, useSearchParams } from "next/navigation"
import { DemoNotice } from "@/components/demo-notice"
import type { PaletteApp, PaletteTarget } from "@/components/command-palette"
import { Chat, CommandPalette, NewLoopDialog, SearchPage, usePreloadRest } from "@/components/lazy-parts"
import { LoopPage, type LoopPageHandle } from "@/components/loop-page"
import { LoopSidebar } from "@/components/loop-sidebar"
import { ProblemLine } from "@/components/problem-line"
import { RunStatus } from "@/components/run-steps"
import { CollapsedSidebarToggle } from "@/components/sidebar-toggle"
import { Button } from "@/components/ui/button"
import { SidebarInset } from "@/components/ui/sidebar"
import { deleteLoop, fetchFindings, fetchLoops, markLoopSeen, saveLoopEdit, startLoop, startRun, stopRun, updateLoop } from "@/lib/api"
import { useChats } from "@/lib/chats"
import type { LoopEdit } from "@/lib/loop-edit"
import { opensNewLoop, outcomeOf, sameAttempt, type Attempt, type NewLoop } from "@/lib/new-loop"
import { pathOf, placeOf, type LoopTab, type Place, type SearchFor } from "@/lib/place"
import { DEMO } from "@/lib/demo/config"
import { isGone, problemOf, Refused } from "@/lib/refused"
import { useRuns, useVisible } from "@/lib/runs"
import { isLive } from "@/lib/run-text"
import { RunsOver } from "@/lib/runs-over"
import { appsAcross, rememberOpened } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import type { Loop, RepeatValue, RunRecord } from "@/lib/types"
import { cn } from "@/lib/utils"

/** The loop the app opens on: whichever was viewed last. */
const LAST_LOOP_KEY = "idearadar:last-loop"

/** Goes to a place in the app, which its address follows. Next keeps usePathname
 *  and useSearchParams in step with the browser's own history. */
function go(place: Place, how: "push" | "replace" = "push") {
  const path = pathOf(place)
  if (path === window.location.pathname + window.location.search) return
  window.history[how === "push" ? "pushState" : "replaceState"](null, "", path)
}
/** Still here, however long an answer took. */
const isAt = (place: Place) => window.location.pathname === pathOf(place)
/** Something that has the keys to itself. A Dropdown's kind lays a shield over
 *  the page. The new chat's list of prompts is no popup, though it's a listbox. */
const popupOpen = () => Array.from(document.querySelectorAll("[role=dialog], [role=alertdialog], [role=menu], [data-slot=popup-shield]"))
  .some(el => el.checkVisibility())
const openChat = (id: number | null) => go({ kind: "chat", id })

export default function Home() {
  /** Null until they're loaded. */
  const [loops, setLoops] = useState<Loop[] | null>(null)
  // What the address says is on screen. The page only answers to ones it knows.
  const pathname = usePathname()
  const query = useSearchParams().toString()
  const path = query ? `${pathname}?${query}` : pathname
  const place = useMemo((): Place => placeOf(path) ?? { kind: "home" }, [path])
  const view = place.kind === "chat" || place.kind === "search" ? place.kind : "loop"
  const tab: LoopTab = place.kind === "loop" ? place.tab : "findings"
  // The chat stays mounted while a loop is on screen, so what is typed in it
  // survives a look at a loop, and the loop keeps its filters the same way.
  const [lastPlace, setLastPlace] = useState<{ loopId: number | null; chatId: number | null }>({ loopId: null, chatId: null })
  const selectedLoopId = place.kind === "loop" ? place.id : lastPlace.loopId
  const chatId = place.kind === "chat" ? place.id : lastPlace.chatId
  if (selectedLoopId !== lastPlace.loopId || chatId !== lastPlace.chatId) setLastPlace({ loopId: selectedLoopId, chatId })
  // The last search stays mounted too. Asked for again, it starts afresh (`n`).
  const [searched, setSearched] = useState<{ path: string; search: SearchFor } | null>(null)
  if (place.kind === "search" && searched?.path !== path) setSearched({ path, search: place })
  const [searchNo, setSearchNo] = useState(0)
  /** How many times a finding was changed in the search results. */
  const [changes, setChanges] = useState(0)
  const onChanged = useCallback(() => setChanges(n => n + 1), [])
  const chats = useChats()
  // Not drawn before the first look at a chat, which would load it with the page.
  const [chatOpened, setChatOpened] = useState(view === "chat")
  if (view === "chat" && !chatOpened) setChatOpened(true)
  usePreloadRest(view === "chat" && chats.chats !== null)

  const selectedLoop = loops?.find(l => l.id === selectedLoopId) ?? null

  // ⌘K (chat 2026-10-29). Its "Apps in …" shortcuts are the loop's watched apps.
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [loopApps, setLoopApps] = useState<Record<number, PaletteApp[]>>({})
  const onApps = useCallback((loopId: number, apps: PaletteApp[]) => setLoopApps(prev => ({ ...prev, [loopId]: apps })), [])
  const allApps = useMemo(() => appsAcross(loops ?? []), [loops])
  const loopPage = useRef<LoopPageHandle>(null)
  /** A result in another loop, whose page opens with it. */
  const [opening, setOpening] = useState<PaletteTarget | null>(null)
  const [prevLoopId, setPrevLoopId] = useState(selectedLoopId)
  if (selectedLoopId !== prevLoopId) {
    setPrevLoopId(selectedLoopId)
    // Only the first time, not on a later visit.
    if (opening && opening.loopId !== selectedLoopId) setOpening(null)
  }

  /** The New loop dialog. Each opening is a new one (`n`), so it starts empty. */
  const [newLoop, setNewLoop] = useState({ open: false, n: 0 })
  const openNewLoop = useCallback(() => setNewLoop(prev => (prev.open ? prev : { open: true, n: prev.n + 1 })), [])
  /** A press of Start that got no answer, until its loop turns up or the dialog closes. */
  const attempt = useRef<Attempt | null>(null)
  /** The loops haven't been read since. */
  const [unsure, setUnsure] = useState(false)
  const setAttempt = useCallback((next: Attempt | null) => {
    attempt.current = next
    setUnsure(next !== null)
  }, [])
  const closeNewLoop = useCallback(() => {
    setAttempt(null)
    setNewLoop(prev => ({ ...prev, open: false }))
  }, [setAttempt])

  // While rows are ticked, ⌘K belongs to the table's selection bar (its
  // actions); the palette takes it back once the selection clears.
  const anyChecked = useRef(false)
  const onChecked = useCallback((any: boolean) => { anyChecked.current = any }, [])
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (opensNewLoop(e, popupOpen)) {
        e.preventDefault()
        return openNewLoop()
      }
      if (anyChecked.current || e.defaultPrevented) return
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault()
        if (!newLoop.open) setPaletteOpen(open => !open)
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [openNewLoop, newLoop.open])

  // Whether a loop has findings, for what a chat says about a run that added
  // none. Asked once, and again after a run.
  const [findingsIn, setFindingsIn] = useState<Record<number, boolean>>({})

  // The loaders set state in `.then` rather than after an `await`. Either way
  // nothing is set synchronously, but react-hooks/set-state-in-effect cannot
  // see past an await, so it would flag the effects that call them.
  const { refresh: refreshChats } = chats
  const loopsRequest = useRef(0)
  /** Every loop's last run, to notice one that came and went between two polls. */
  const lastRuns = useRef<string | null>(null)
  const refreshLoops = useCallback(() => {
    const req = ++loopsRequest.current
    const asked = attempt.current
    return fetchLoops()
      .then(data => {
        const made = outcomeOf(attempt.current, asked, data)
        if (made === null) setUnsure(false)
        if (made) {
          // Also when a newer request is on its way: its page needs it in the list.
          setLoops(data)
          closeNewLoop()
          go({ kind: "loop", id: made.id, tab: "activity" })
        }
        if (req !== loopsRequest.current) return data
        setLoops(data)
        const now = data.map(l => `${l.id} ${l.latest_run?.id} ${l.latest_run?.state}`).join()
        if (lastRuns.current !== null && lastRuns.current !== now) {
          setFindingsIn({})
          refreshChats()
        }
        lastRuns.current = now
        return data
      })
      .catch(() => {
        // Backend unavailable — keep current data
      })
  }, [refreshChats, closeNewLoop])

  useEffect(() => { refreshLoops() }, [refreshLoops])

  // The app's own address opens the loop viewed last, else the first one.
  useEffect(() => {
    if (place.kind !== "home" || !loops?.length) return
    const last = Number(localStorage.getItem(LAST_LOOP_KEY))
    go({ kind: "loop", id: (loops.find(l => l.id === last) ?? loops[0]).id, tab: "findings" }, "replace")
  }, [place, loops])

  useEffect(() => {
    if (selectedLoopId !== null) localStorage.setItem(LAST_LOOP_KEY, String(selectedLoopId))
  }, [selectedLoopId])

  // A run began or ended, or the server is back: what it can have changed is
  // read again, so nothing needs a reload of the page. A loop's findings follow
  // its last run (components/loop-page.tsx). Without news the loops are still
  // read, since a scheduled run can come and go between two polls.
  const onPoll = useCallback((news: boolean) => {
    if (news) {
      setFindingsIn({})
      refreshChats()
    }
    refreshLoops()
  }, [refreshLoops, refreshChats])
  const runs = useRuns(onPoll)
  const { live, latest, unreachable } = runs

  const openedChat = chats.chats?.find(c => c.id === chatId)
  // The demo forgets its chats when the page is reloaded.
  const forgotten = DEMO && place.kind === "chat" && place.id !== null && !!chats.chats && !openedChat
  useEffect(() => { if (forgotten) go({ kind: "chat", id: null }, "replace") }, [forgotten])
  const askAbout = view !== "chat" ? "" : [...new Set((openedChat?.turns ?? []).flatMap(t => {
    const run = t.role === "result" ? runs.get(t.run_id) : null
    return run?.result?.unmet_needs === 0 && findingsIn[run.loop_id] === undefined ? [run.loop_id] : []
  }))].join(",")
  useEffect(() => {
    for (const id of askAbout ? askAbout.split(",").map(Number) : []) {
      fetchFindings(id).then(found => setFindingsIn(prev => ({ ...prev, [id]: found.length > 0 }))).catch(() => {})
    }
  }, [askAbout])

  // Opening a loop or a chat clears its mark, and so do results that come in
  // while it's being looked at.
  const visible = useVisible()
  const { markSeen: markChatSeen } = chats
  const unreadLoop = visible && view === "loop" && selectedLoop?.unread ? selectedLoop.id : null
  const unreadChat = visible && view === "chat" && openedChat?.unread ? openedChat.id : null
  useEffect(() => {
    if (unreadLoop === null) return
    // Not saved: tried again when the server is back.
    markLoopSeen(unreadLoop)
      .then(() => setLoops(prev => prev && prev.map(l => (l.id === unreadLoop ? { ...l, unread: false } : l))))
      .catch(() => {})
  }, [unreadLoop, unreachable])
  useEffect(() => { if (unreadChat !== null) markChatSeen(unreadChat) }, [unreadChat, markChatSeen])

  /** `price_changed` brings the new one, which every button then shows. */
  const atPrice = <T,>(id: number, what: Promise<T>) => what.catch(err => {
    const price = err instanceof Refused && err.detail.code === "price_changed" ? err.detail.price_usd : undefined
    if (price !== undefined) setLoops(prev => prev && prev.map(l => (l.id === id ? { ...l, full_run_estimate_usd: price } : l)))
    throw err
  })

  async function handleRun(id: number, price: number, edit: LoopEdit | null) {
    if (edit) {
      try {
        await saveLoopEdit(id, edit)
      } finally {
        // Also when only some of it was saved: the next press saves what's left.
        const now = await refreshLoops()
        if (now) setLoops(now)
      }
    }
    await atPrice(id, startRun(id, price)).then(runs.put, err => {
      runs.poll()
      // It was started somewhere else, which is what was asked for.
      if (!(err instanceof Refused && err.detail.code === "already_running")) throw err
    })
  }
  const handleStop = (runId: string) => stopRun(runId).then((run: RunRecord) => runs.put(run), err => { runs.poll(); throw err })
  const handleRepeatChange = (loop: Loop, repeat: RepeatValue, price?: number) =>
    atPrice(loop.id, updateLoop(loop.id, repeat === "off" ? { schedule_enabled: false }
      : price === undefined ? { schedule_interval: repeat }
      : { schedule_enabled: true, schedule_interval: repeat, price_usd: price })).finally(refreshLoops)

  function openLoop(id: number) {
    const from = window.location.href
    const show = () => go({ kind: "loop", id, tab: "findings" })
    if (loops?.some(l => l.id === id)) show()
    // One that was just made, unless the user went somewhere else meanwhile.
    else refreshLoops().then(() => { if (window.location.href === from) show() })
  }

  /** Rejects when it didn't start, or that isn't known. */
  async function handleStartLoop(loop: NewLoop, price: number) {
    const earlier = sameAttempt(attempt.current, loop.name)
    if (!earlier) setAttempt(null)
    const before = earlier?.before ?? (loops ?? []).map(l => l.id)
    let run: RunRecord
    try {
      run = await startLoop(loop, price)
    } catch (err) {
      // Without an answer it may have started all the same. Every later look at
      // the loops checks (refreshLoops), and opens it when it's there.
      const mine = err instanceof Refused ? earlier : { name: loop.name, before }
      if (!(err instanceof Refused)) setAttempt(mine)
      runs.poll()
      await refreshLoops()
      if (mine && attempt.current !== mine) return
      throw err
    }
    setAttempt(null)
    runs.put(run)
    // Its page needs it in the list, also when a newer request for that is on its way.
    const now = await refreshLoops()
    if (now) setLoops(now)
    go({ kind: "loop", id: run.loop_id, tab: "activity" })
  }

  function openPaletteTarget(target: PaletteTarget) {
    if (target.loopId === selectedLoopId) return loopPage.current?.open(target)
    if (target.kind === "finding") rememberOpened(target.id)
    go({ kind: "loop", id: target.loopId, tab: "findings" })
    setOpening(target)
  }

  function openSearch(search: SearchFor) {
    const place: Place = { kind: "search", ...search }
    if (pathOf(place) === searched?.path) setSearchNo(n => n + 1)
    go(place)
  }

  async function handleRenameLoop(id: number, name: string) {
    const saved = await updateLoop(id, { name })
    // The new revision has the Activity tab read its log again.
    setLoops(prev => prev && prev.map(l => (l.id === id ? { ...l, name: saved.name, revision: saved.revision } : l)))
    // Chats and runs name their loop too.
    refreshLoops()
    refreshChats()
    runs.poll()
  }

  async function handleDeleteLoop(id: number) {
    await deleteLoop(id).catch(err => {
      if (!isGone(err)) throw err
    })
    setLoops(prev => prev && prev.filter(l => l.id !== id))
    setLastPlace(prev => (prev.loopId === id ? { ...prev, loopId: null } : prev))
    // The loop on screen is gone: land on a new chat rather than a loop
    // picked for you.
    const now = placeOf(window.location.pathname)
    if (now?.kind === "loop" && now.id === id) go({ kind: "chat", id: null }, "replace")
    refreshLoops()
    refreshChats()
    runs.poll()
  }

  // Said out loud where it belongs: on its loop's page, and in its chat.
  const heard = latest !== null && (view === "loop" ? latest.loop_id === selectedLoopId
    : view === "chat" && !!openedChat?.turns.some(t => t.role === "run" && t.run_id === latest.id))

  const { known, need } = runs
  const over = useMemo(() => ({ need, isOver: (id: string) => known[id] === null || (!!known[id] && !isLive(known[id])) }), [known, need])

  return (
    <RunsOver value={over}>
      <RunStatus run={latest} shown={heard} />
      <LoopSidebar
        loops={loops}
        live={live}
        selectedLoopId={view === "loop" ? selectedLoopId : null}
        chats={chats.chats ?? []}
        selectedChatId={view === "chat" ? chatId : null}
        newChatActive={view === "chat" && chatId === null}
        onSelect={id => go({ kind: "loop", id, tab: "findings" })}
        onNewChat={() => openChat(null)}
        onSelectChat={openChat}
        onDeleteChat={async id => {
          await chats.remove(id)
          setLastPlace(prev => (prev.chatId === id ? { ...prev, chatId: null } : prev))
          if (isAt({ kind: "chat", id })) go({ kind: "chat", id: null }, "replace")
        }}
        onSearch={() => setPaletteOpen(true)}
        onRenameLoop={handleRenameLoop}
        onDeleteLoop={handleDeleteLoop}
      />

      {/* Exactly the window's height — less the inset frame's 8px top and
          bottom at md, where the frame starts (Fluid's default 768px
          breakpoint) — so the page itself never scrolls. Each tab scrolls
          inside its own area instead, under a top bar and tabs that stay put,
          and the side peek's full height is the window's. */}
      <SidebarInset className="h-svh md:h-[calc(100svh-1rem)]">
        <div className={view === "chat" ? "contents" : "hidden"}>
          {chatOpened && <Chat
            chatId={chatId} chats={chats} loops={loops} runs={runs} hasFindings={id => findingsIn[id]}
            // Unless the user went to look at something else meanwhile.
            onChatCreated={id => { if (isAt({ kind: "chat", id: null })) go({ kind: "chat", id }, "replace") }}
            // Every chat: a change to a loop can change prices in another one.
            onDone={() => { refreshLoops(); refreshChats(); runs.poll() }} onStop={handleStop} onOpenLoop={openLoop}
            onOpenFinding={(loopId, id) => openPaletteTarget({ kind: "finding", loopId, id })}
            onNewLoop={openNewLoop} newLoopOpen={newLoop.open}
          />}
        </div>

        {selectedLoop && (
          <LoopPage
            key={selectedLoop.id} ref={loopPage} loop={selectedLoop} loops={loops ?? []} tab={tab} shown={view === "loop"} opening={opening} changes={changes} runs={runs}
            chatIds={(chats.chats ?? []).map(c => c.id)}
            onTab={next => go({ kind: "loop", id: selectedLoop.id, tab: next })}
            onRun={(price, edit) => handleRun(selectedLoop.id, price, edit)} onStop={handleStop}
            onRepeatChange={(repeat, price) => handleRepeatChange(selectedLoop, repeat, price)}
            onOpenLoop={openLoop} onOpenChat={openChat} onLoopChanged={refreshLoops} onApps={onApps} onChecked={onChecked}
          />
        )}
        {searched && loops && (
          <SearchPage
            key={`${searchNo} ${searched.path}`} search={searched.search} loops={loops} shown={view === "search"}
            unreachable={runs.unreachable} onChanged={onChanged} onChecked={onChecked}
          />
        )}
        {view === "loop" && !selectedLoop && (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center">
            {/* No top bar here, so the closed sidebar's toggle sits where the
                top bar would put it: 8px in, centred in the first 48px. */}
            <CollapsedSidebarToggle className="absolute left-2 top-2" />
            {loops === null ? unreachable && <ProblemLine problem={problemOf(null)} /> : place.kind === "loop" ? (
              <p className={cn(typeClass("body"), "text-muted-foreground")}>This watchlist was deleted.</p>
            ) : loops.length === 0 && (
              <>
                <p className={cn(typeClass("body"), "text-muted-foreground")}>No watchlist selected.</p>
                <Button size="compact" onClick={() => openChat(null)}>
                  Create your first watchlist
                </Button>
              </>
            )}
          </div>
        )}
      </SidebarInset>

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        loops={loops ?? []}
        // The results are in no watchlist, so there it lists them all, and all their apps.
        currentLoop={view === "search" ? null : selectedLoop}
        currentApps={view === "search" ? allApps : (selectedLoopId !== null && loopApps[selectedLoopId]) || []}
        onOpen={openPaletteTarget}
        onSearch={openSearch}
      />
      {DEMO && <DemoNotice />}
      {newLoop.n > 0 && (
        <NewLoopDialog
          key={newLoop.n} open={newLoop.open} loops={loops} live={live} unreachable={unreachable} unsure={unsure}
          onClose={closeNewLoop} onStart={handleStartLoop}
        />
      )}
    </RunsOver>
  )
}
