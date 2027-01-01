"use client"

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { flushSync } from "react-dom"
import { AnimatePresence } from "motion/react"
import { IconEdit } from "@tabler/icons-react"
import type { CardData, ChatRecord, Limits, Loop, Turn } from "@/lib/types"
import type { Chats } from "@/lib/chats"
import type { Runs } from "@/lib/runs"
import { AssistantReply } from "@/components/assistant-reply"
import { ChangeCard } from "@/components/change-card"
import { Answers, Choices } from "@/components/chat-choices"
import { AssistantLine, UserLine } from "@/components/chat-lines"
import { ChatAnnouncer, ChatScope } from "@/components/chat-scope"
import { preloadNewLoop, preloadOn } from "@/components/lazy-parts"
import { PlanCard } from "@/components/plan-card"
import { ProblemLine } from "@/components/problem-line"
import { RunCard } from "@/components/run-card"
import { RunResultMessage } from "@/components/run-result"
import { WatchIdeas } from "@/components/watch-ideas"
import { Button } from "@/components/ui/button"
import { InputMessage } from "@/components/ui/input-message"
import { Tooltip } from "@/components/ui/tooltip"
import { CollapsedSidebarToggle } from "@/components/sidebar-toggle"
import { afterScroll, afterTurns, isAtEnd, topFor, type Anchor } from "@/lib/chat-scroll"
import { groupTurns, justSent, openAnswers, openChoices, planOf } from "@/lib/chat-turns"
import { DEMO } from "@/lib/demo/config"
import { DEMO_IDEAS } from "@/lib/demo/ideas"
import { fontWeights } from "@/lib/font-weight"
import { problemOf, type Problem } from "@/lib/refused"
import { approvePrice, resultOf, textOf } from "@/lib/run-text"
import { shortAppName } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import { COMPOSER_ID } from "@/lib/use-action"
import { cn } from "@/lib/utils"

const NO_TURNS: Turn[] = []
const placeOf = (el: HTMLElement) => ({ top: el.scrollTop, height: el.scrollHeight, view: el.clientHeight })
const muted = cn(typeClass("body"), "text-muted-foreground")

interface ChatProps {
  /** Null for a new chat, which is saved once its first message is sent. */
  chatId: number | null
  chats: Chats
  /** Null until they're loaded. */
  loops: Loop[] | null
  runs: Runs
  /** Whether a loop has findings, once that's known. */
  hasFindings: (loopId: number) => boolean | undefined
  onChatCreated: (id: number) => void
  /** Something was approved or started: the loops and the run that's going may
   *  have changed. */
  onDone: () => void
  /** Rejects when the server refuses it. */
  onStop: (runId: string) => Promise<unknown>
  onOpenLoop: (loopId: number) => void
  /** Opens a finding's panel, on its loop's page. */
  onOpenFinding: (loopId: number, id: number) => void
  /** Opens the New loop dialog, which `newLoopOpen` says is there. */
  onNewLoop: () => void
  newLoopOpen: boolean
}

/** What's in the message box of one chat, and on its way from there. */
interface Box {
  draft: string
  /** The message that's on its way to the server. */
  sending: string | null
  /** What went wrong with the last message. Not part of the chat. */
  problem: Problem | null
  /** How many buttons in the chat the server hasn't answered yet. */
  acting: number
}
const EMPTY_BOX: Box = { draft: "", sending: null, problem: null, acting: 0 }

/** Holds everything else in the chat until it's answered. */
type During = <T>(what: Promise<T>) => Promise<T>

/**
 * A chat: start a loop, or change the ones you have. The assistant answers with
 * a card, and nothing happens until it's approved. A chat isn't part of a loop:
 * it can be about several, and it's saved in the sidebar either way.
 *
 * Stays mounted while the user looks at loops, and keeps every chat's message box, so
 * what's typed or sent in one never shows up in another.
 */
export function Chat({ chatId, onChatCreated, ...rest }: ChatProps) {
  const key = chatId ?? "new"
  const [boxes, setBoxes] = useState<Partial<Record<string | number, Box>>>({})
  const update = (change: (box: Box) => Partial<Box>) => setBoxes(prev => {
    const box = prev[key] ?? EMPTY_BOX
    return { ...prev, [key]: { ...box, ...change(box) } }
  })
  const setBox = (change: Partial<Box>) => update(() => change)
  const during = <T,>(what: Promise<T>) => {
    update(box => ({ acting: box.acting + 1 }))
    // At once, so the buttons are back on when useAction puts the cursor on one.
    return what.finally(() => flushSync(() => update(box => ({ acting: box.acting - 1 }))))
  }

  async function send(text: string) {
    setBox({ draft: "", sending: text, problem: null })
    try {
      const id = await rest.chats.send(chatId, text)
      if (chatId === null) onChatCreated(id)
    } catch (err) {
      // Nothing was saved, so the words go back in the box.
      setBox({ draft: text, problem: problemOf(err) })
    } finally {
      setBox({ sending: null })
    }
  }

  return (
    <Conversation
      key={key} chatId={chatId} box={boxes[key] ?? EMPTY_BOX} onDraft={draft => setBox({ draft })} onSend={send} during={during} {...rest}
    />
  )
}

/** One chat, from the moment it's opened. */
function Conversation({ chatId, box, onDraft, onSend, during, chats: store, loops, runs, onDone, onNewLoop, newLoopOpen, ...rest }: Omit<ChatProps, "onChatCreated"> & {
  box: Box
  onDraft: (draft: string) => void
  onSend: (text: string) => void
  during: During
}) {
  const chat = store.chats?.find(c => c.id === chatId)
  const { draft, sending, problem, acting } = box
  const waiting = sending !== null || !!chat?.replying
  // A message shows at once, with Thinking under it, instead of once the server
  // has it. From then on the chat has both turns itself.
  const saved = chat?.turns ?? NO_TURNS
  const unsaved = chat?.replying ? null : sending
  const turns = useMemo(() => unsaved === null ? saved : [...saved, ...justSent(unsaved)], [saved, unsaved])
  // An approval and a message never cross: one can change what the other is about.
  const blocked = waiting || acting > 0

  // Every run it mentions.
  const { need, unreachable } = runs
  useEffect(() => {
    need(turns.flatMap(t => (t.role === "run" || t.role === "result" ? [t.run_id] : [])))
  }, [turns, need])
  // The card of a run that's going says it itself.
  const going = turns.some(t => t.role === "run" && t.run_id === runs.live?.id)
  const trouble = problem ?? (unreachable && !going ? problemOf(null) : null)

  // What the user sends or starts comes into view. What grows or comes by itself (a
  // run, its result) is followed only from the end, so reading back up isn't
  // interrupted (lib/chat-scroll.ts).
  const scroller = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const view = useRef({ anchor: "end" as Anchor, put: 0, atEnd: true, turns: 0 })
  const empty = turns.length === 0
  const place = useCallback(() => {
    const el = scroller.current
    // No height while a loop is on screen instead.
    if (!el?.clientHeight) return
    const card = [...el.querySelectorAll("[data-card=run]")].at(-1)
    const top = topFor(view.current.anchor, {
      height: el.scrollHeight, view: el.clientHeight,
      card: card ? card.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop : null,
    })
    if (top !== null) {
      el.scrollTop = top
      view.current.put = el.scrollTop
    }
    view.current.atEnd = isAtEnd(placeOf(el))
  }, [])
  useLayoutEffect(() => {
    const now = view.current
    now.anchor = afterTurns(now.anchor, now.atEnd, turns.slice(now.turns))
    now.turns = turns.length
    place()
  }, [turns, place])
  useLayoutEffect(() => {
    if (!problem) return
    view.current.anchor = "end"
    place()
  }, [problem, place])
  useEffect(() => {
    if (!scroller.current || !content.current) return
    const follow = new ResizeObserver(place)
    follow.observe(content.current)
    follow.observe(scroller.current)
    return () => follow.disconnect()
  }, [empty, place])
  function onScroll(el: HTMLElement) {
    if (!el.clientHeight) return
    const now = placeOf(el)
    view.current.anchor = afterScroll(view.current.anchor, view.current.put, now)
    view.current.atEnd = isAtEnd(now)
  }

  // The message box is off while a reply is on its way, which drops the cursor.
  // Put it back, unless the user has moved on to something else.
  const wasWaiting = useRef(false)
  useEffect(() => {
    if (wasWaiting.current && !waiting && document.activeElement === document.body) {
      document.getElementById(COMPOSER_ID)?.focus({ preventScroll: true })
    }
    wasWaiting.current = waiting
  }, [waiting])

  const openCard = turns.flatMap((t): CardData[] => t.role === "assistant" ? t.cards : []).findLast(c => c.state === "open")
  const leaveOut = openCard?.kind === "plan" && openCard.apps.length > 1 ? openCard.apps.at(-1) : null

  // The message of the suggestion being pointed at.
  const [preview, setPreview] = useState<string | null>(null)
  // The cursor came to the box from a suggestion, not from the user: the edge
  // stays as it was, instead of darkening under a tag that was tapped.
  const [quiet, setQuiet] = useState(false)
  /** A suggestion goes in the message box, to be sent or changed. */
  function fill(message: string) {
    onDraft(message)
    requestAnimationFrame(() => {
      const box = document.getElementById(COMPOSER_ID)
      if (!(box instanceof HTMLTextAreaElement)) return
      if (document.activeElement !== box) setQuiet(true)
      box.focus({ preventScroll: true })
      box.setSelectionRange(message.length, message.length)
    })
  }

  const composer = (
    <InputMessage
      value={draft}
      onValueChange={onDraft}
      onSend={value => { if (value.trim() && !blocked) onSend(value.trim()) }}
      // On during an approval, which then puts the cursor here. What's typed waits.
      disabled={waiting}
      placeholder={empty ? preview ?? "Name an app or category to track"
        : leaveOut ? `Try “leave out ${shortAppName(leaveOut.name)}”`
        : openCard ? "Say what to change" : "Ask about your watchlists"}
      history={turns.flatMap(t => (t.role === "user" && !t.action_id ? [t.text] : []))}
      sendLabel="Send"
      textareaProps={{ id: COMPOSER_ID, "aria-label": "Message", onBlur: () => setQuiet(false) }}
      // Undefined takes Fluid's focus and hover edge off, for the resting one.
      style={quiet ? { boxShadow: undefined } : undefined}
      // One row that grows as you type: there is nothing beside the send button
      // to fill Fluid's second one. That one is the last div, next to the text.
      // One surface over the page. In dark mode Fluid's own resting edge is a 2%
      // line that doesn't show, so ours takes its place: with both, one outside
      // and one inside, the edge was 2px.
      className="w-full flex-row items-end bg-surface-3 dark:shadow-none dark:ring-1 dark:ring-border/60 [&>div:first-child]:flex-1 [&>div:last-of-type]:h-9 [&_textarea]:block"
    />
  )

  const answers = openAnswers(turns)
  const last = turns.at(-1)

  return (
    <ChatScope id={chatId} blocked={blocked}>
      <ChatAnnouncer
        turns={chat ? saved : null}
        resultWords={id => {
          const run = runs.get(id)
          return run === null ? "" : run ? textOf(resultOf(run)) : null
        }}
      />
      <div className="flex min-h-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-border px-4">
          <CollapsedSidebarToggle className="-ml-2 -mr-1" />
          <h2 className={cn(typeClass("body"), "min-w-0 truncate")} style={{ fontVariationSettings: fontWeights.semibold }}>
            {chat?.title ?? (chatId === null ? "New" : "")}
          </h2>
          {chat?.recorded && <span className={cn(muted, "ml-auto shrink-0")}>Demo chat</span>}
          {chatId === null && (
            // Closed under the dialog: C can open it while the button is pointed at.
            // 32px around a 16px glyph, like the sidebar's icon buttons: icon-compact's
            // 14px looks too small beside them.
            <Tooltip content="Use form" shortcut="C" side="bottom" forceOpen={newLoopOpen ? false : undefined}>
              <Button variant="ghost" size="icon" aria-label="Use form" aria-keyshortcuts="C" onClick={onNewLoop} {...preloadOn(preloadNewLoop)} className="-mr-2 ml-auto size-8 shrink-0">
                <IconEdit />
              </Button>
            </Tooltip>
          )}
        </header>

        {chatId !== null && !chat ? (
          // Loading, or gone.
          <div className="flex flex-1 items-center justify-center px-4 text-center">
            {store.chats && <p className={muted}>This chat was deleted.</p>}
            {!store.chats && unreachable && <ProblemLine problem={problemOf(null)} />}
          </div>
        ) : empty ? (
          // The message box rests in the exact middle, however much is under it, and
          // grows downward: both rows are half the page, so the heading stays. The
          // 76px more at the bottom are the gap and the box at rest (24 + 52).
          <div className="min-h-0 flex-1 overflow-y-auto px-4">
            <div className="mx-auto grid min-h-full w-full max-w-160 grid-rows-2 gap-6 pt-6 pb-25">
              <div className="flex flex-col justify-end gap-1.5 text-center">
                <h1 className="text-[22px] leading-7" style={{ fontVariationSettings: fontWeights.semibold }}>What should we look into?</h1>
                <p className={cn(typeClass("subtitle"), "text-muted-foreground")}>
                  We find unmet needs in app reviews and score their business potential.
                </p>
              </div>
              <div className="flex flex-col gap-6">
                {composer}
                <div className="flex flex-col gap-4">
                  <ProblemLine problem={trouble} />
                  {/* Once the server has answered: without it there's no one to send to. */}
                  {loops && !waiting && <WatchIdeas ideas={DEMO ? DEMO_IDEAS : undefined} draft={draft} onPreview={setPreview} onPick={fill} />}
                </div>
              </div>
            </div>
          </div>
        ) : (
          <>
            <div
              ref={scroller} data-scroller className="min-h-0 flex-1 overflow-y-auto px-4"
              onScroll={e => onScroll(e.currentTarget)}
            >
              <div
                ref={content}
                className="mx-auto flex w-full max-w-160 flex-col gap-6 pt-20 pb-8"
              >
                {/* A saved chat opens at rest instead of playing in. */}
                <AnimatePresence initial={false}>
                  {groupTurns(turns, t => t.role === "user").map(({ first, items }) => items[0].role === "user" ? (
                    <UserLine key={first}>{items[0].text}</UserLine>
                  ) : (
                    <div key={first} className="flex w-full flex-col items-start gap-3">
                      {items.map((turn, n) => (
                        <Entry key={n} turn={turn} chat={chat!} store={store} loops={loops} runs={runs} onDone={onDone} during={during} {...rest} />
                      ))}
                    </div>
                  ))}
                </AnimatePresence>
                {/* The server stopped while it was answering, in an old chat. */}
                {!waiting && !problem && last?.role === "user" && !last.action_id && (
                  <p className={muted}>The reply was cut short. Send that again.</p>
                )}
                <ProblemLine problem={trouble} />
              </div>
            </div>
            <div className="shrink-0 px-4 pb-6">
              <div className="mx-auto w-full max-w-160">
                <Answers choices={answers} onChoose={c => during(store.act(chat!.id, c.action_id, c.price_usd))} />
                {composer}
              </div>
            </div>
          </>
        )}
      </div>
    </ChatScope>
  )
}

/** One turn that isn't the user's. */
function Entry({ turn, chat, store, loops, runs, hasFindings, during, onDone, onStop, onOpenLoop, onOpenFinding }: {
  turn: Turn
  chat: ChatRecord
  store: Chats
  during: During
} & Pick<ChatProps, "loops" | "runs" | "hasFindings" | "onDone" | "onStop" | "onOpenLoop" | "onOpenFinding">) {
  /** Approve a card or use a choice. Refused, the reason can be news as well:
   *  another run is going, or the loop is gone. */
  const act = (id: string, price: number | null, limits?: Limits) => during(store.act(chat.id, id, price, limits)).finally(onDone)

  if (turn.role === "user") return null
  if (turn.role === "assistant") {
    return (
      <>
        <AssistantReply turn={turn} />
        {turn.cards.map(card => card.kind === "plan" ? (
          <PlanCard
            key={card.card_id} card={card} onOpenLoop={onOpenLoop}
            loops={loops ?? undefined} onEdit={change => during(store.saveCard(chat.id, card.card_id, change))}
            onStart={(limits, price) => act(card.card_id, price, limits)}
          />
        ) : (
          <ChangeCard
            key={card.card_id} card={card} onOpenLoop={onOpenLoop} onApprove={() => act(card.card_id, approvePrice(card))}
            unsaid={!chat.turns.some(t => t.role === "user" && t.action_id === card.card_id)}
          />
        ))}
        <Choices choices={openChoices(turn.choices)} onChoose={c => act(c.action_id, c.price_usd)} onOpenLoop={onOpenLoop} />
      </>
    )
  }

  // Undefined while it isn't known, null when it was deleted with its loop.
  const run = runs.get(turn.run_id)
  if (!run) {
    // Said once, though a run can have two turns.
    const said = (turn.role === "result" && chat.turns.some(t => t.role === "run" && t.run_id === turn.run_id))
      // The card it came from says so itself.
      || (run === null && chat.turns.some(t => t.role === "assistant" && t.cards.some(c => c.state === "loop_deleted")))
    if (said) return null
    return run === null ? <AssistantLine muted>{["The watchlist was deleted."]}</AssistantLine>
      : runs.unreachable ? null : <ProblemLine problem={runs.problems[turn.run_id] ?? null} />
  }
  if (turn.role === "run") {
    return (
      <RunCard run={run} plan={planOf(chat.turns, run.id)} unreachable={runs.unreachable} onStop={() => onStop(run.id)} />
    )
  }
  const exists = loops?.some(l => l.id === run.loop_id) ?? false
  return (
    <RunResultMessage
      run={run} choices={turn.choices} before={{ hasFindings: hasFindings(run.loop_id) }}
      onChoose={c => act(c.action_id, c.price_usd)} onOpenLoop={onOpenLoop}
      onOpenFinding={exists ? id => onOpenFinding(run.loop_id, id) : undefined}
      onViewFindings={exists ? () => onOpenLoop(run.loop_id) : undefined}
    />
  )
}
