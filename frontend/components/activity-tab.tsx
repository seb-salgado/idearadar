"use client"

import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from "react"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import {
  IconBook,
  IconCalendar,
  IconAlertCircle,
  IconFlag,
  IconMinus,
  IconPencil,
  IconPlayerPlay,
  IconPlus,
  IconReload,
  IconRepeat,
} from "@tabler/icons-react"
import type { IconComponent } from "@/lib/icon-context"
import { ActivityApps, DID } from "@/components/activity-apps"
import { ActivitySettings } from "@/components/activity-settings"
import { ActivityBox, RunLog } from "@/components/activity-log"
import { withStars } from "@/components/chat-lines"
import { FoundInIcons } from "@/components/found-in"
import { repeatValue } from "@/components/app-topbar"
import { TryAgain } from "@/components/try-again"
import { LiveSteps, useRunSeconds } from "@/components/run-steps"
import { FluidHoverHighlight } from "@/components/fluid-hover-highlight"
import { OpportunityPotentialBadge } from "@/components/opportunity-potential-badge"
import { ChatMessage } from "@/components/ui/chat-message"
import { useFluidHover, useRegisterFluidHoverItem } from "@/hooks/use-fluid-hover"
import { byScore, EVERY, listOf, openIdOf, stepsOf, timeline, until } from "@/lib/activity"
import { fetchActivity, fetchLoopRuns } from "@/lib/api"
import { seedIconCache } from "@/lib/app-icons"
import { focusRing, focusRingInset } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { displayName, formatDate, formatDuration, plural } from "@/lib/format"
import { isGone } from "@/lib/refused"
import { logOf } from "@/lib/run-log"
import { activityOf, clock, gapWords, isLive, sortedToo } from "@/lib/run-text"
import { shortAppName } from "@/lib/search"
import { spring } from "@/lib/springs"
import { typeClass } from "@/lib/type-scale"
import type { Activity, ActivityRun, AppChange, Finding, Loop, LoopEvent, LoopSetup, RunFinding, RunRecord } from "@/lib/types"
import { cn } from "@/lib/utils"

/**
 * The Activity tab (chat 2026-12-19, version C6a): what the loop did, newest
 * first, with what's scheduled above Today, and the apps it watches on the right.
 *
 * Everything is open. A run is its sentence, its findings and its log, every
 * run the same, and only the log opens and closes. Everything in a run shares
 * two edges: the sentence's left one, and the right one that the dates, the
 * potential badges and the log's box all end on.
 */

const body = typeClass("body")
const muted = cn(body, "text-muted-foreground")

interface OpenFindingProps {
  openFinding: (finding: RunFinding) => void
  /** The finding whose panel is open on this tab (lib/activity.ts, openIdOf). */
  openFindingId: number | null
}

export function ActivityTab({ loop, rows, run, unreachable, onStarted, onLoopChanged, onShowApp, chatIds, onOpenChat, onOpenLoop, suggestions, ...open }: OpenFindingProps & {
  loop: Loop
  /** The Findings table's findings. A new list (a run ended, a rating was saved)
   *  means the runs' findings may read differently too, so it reloads. */
  rows: Finding[]
  /** This loop's run: the one going, or the one that ended while the app was
   *  open. */
  run: RunRecord | null
  /** The server is away, so `run` is the last that's known. */
  unreachable: boolean
  /** A run was started here. */
  onStarted: (run: RunRecord) => void
  onLoopChanged: () => void
  onShowApp: (appId: string) => void
  /** The chats there still are: a deleted one gets no link. */
  chatIds: number[]
  onOpenChat: (chatId: number) => void
  onOpenLoop: (loopId: number) => void
  /** The suggested apps, for the settings. */
  suggestions: ReactNode
}) {
  const loopId = loop.id
  // Undefined until the first load is in, null when it failed.
  const [activity, setActivity] = useState<Activity | null | undefined>(undefined)
  // The same runs with how they ended. An old one has no steps, and keeps its log.
  const [records, setRecords] = useState<Record<string, RunRecord>>({})
  // The moment the tab was opened. Fixed, so a re-render never moves Today.
  const [now] = useState(() => new Date())

  // Loads can overlap; only the newest one's answer counts.
  const request = useRef(0)
  const changed = useRef(onLoopChanged)
  useEffect(() => { changed.current = onLoopChanged }, [onLoopChanged])
  const load = useCallback(() => {
    const req = ++request.current
    return Promise.all([fetchActivity(loopId), fetchLoopRuns(loopId)])
      .then(([next, runs]) => {
        if (req !== request.current) return
        seedIconCache(Object.fromEntries([...next.apps, ...next.removed].map(a => [a.app_id, a.icon_url])))
        setActivity(next)
        setRecords(Object.fromEntries(runs.map(r => [r.id, r])))
      })
      .catch(err => {
        // Deleted: the list of loops closes its page.
        if (isGone(err)) return changed.current()
        console.error("Loading the activity failed", err)
        // What is already on screen stays.
        if (req === request.current) setActivity(prev => prev ?? null)
      })
  }, [loopId])
  // A change to the loop, like its schedule, is in the activity too, and can
  // change what trying a run again costs.
  useEffect(() => { load() }, [load, rows, loop.revision])

  const inChat = (id?: number | null) => id && chatIds.includes(id) ? <InChat onOpen={() => onOpenChat(id)} /> : null

  if (!activity) {
    return activity === null ? <p className={cn(muted, "flex-1 px-4 py-6")}>Couldn&rsquo;t load the activity</p> : null
  }
  // Until the reload that follows a run's end is in, it stays where it was.
  const current = run && !activity.runs.some(r => r.run_id === run.id) ? run : null
  return (
    <div className="@container relative min-w-0 flex-1 overflow-y-auto">
      <div className="flex flex-col @4xl:min-h-full @4xl:flex-row">
        <section aria-label="Activity" className="min-w-0 flex-1 px-4 py-6">
          <div className="max-w-[60rem]">
            <ol>
              <Upcoming loop={loop} now={now} />
              <Event when={<When>{dateOf(now)}</When>} title={<Strong>Today</Strong>} />
              {current && <CurrentRun run={current} unreachable={unreachable} />}
              {timeline(
                activity.runs,
                activity.changes,
                activity.events.filter(e => e.what !== "created"),
              ).map(e => "event" in e ? (
                <Event
                  key={`event-${e.event.id}`} icon={eventIcon[e.event.what]} when={whenOf(e.event.at)}
                  title={<><LoopEventSentence event={e.event} />{inChat(e.event.chat_id)}</>}
                />
              ) : "run" in e && records[e.run.run_id] && !records[e.run.run_id].legacy ? (
                <Event
                  key={e.run.run_id} icon={runIcon(e.run)} alert={e.run.status === "error"} when={whenOf(e.run.started_at)}
                  title={<h3><EndedSentence run={records[e.run.run_id]} findings={e.run.findings_count} /></h3>}
                >
                  <Findings findings={e.run.findings} {...open} />
                  <Gaps run={records[e.run.run_id]} />
                  {/* Only after the last run: a newer one has tried again itself. */}
                  {loop.latest_run?.id === e.run.run_id && !(run && isLive(run)) && (
                    <div className="py-2 empty:hidden"><TryAgain run={records[e.run.run_id]} onStarted={onStarted} onStale={load} onOpenLoop={onOpenLoop} /></div>
                  )}
                  <RunLog steps={logOf(records[e.run.run_id], e.run)} duration={durationOf(e.run)} />
                </Event>
              ) : "run" in e ? (
                <Event
                  key={e.run.run_id} icon={runIcon(e.run)} alert={e.run.status === "error"} when={whenOf(e.run.started_at)}
                  title={<h3><RunSentence run={e.run} /></h3>}
                >
                  <Findings findings={e.run.findings} {...open} />
                  {records[e.run.run_id] && <Gaps run={records[e.run.run_id]} />}
                  <RunLog steps={stepsOf(e.run)} duration={durationOf(e.run)} />
                </Event>
              ) : (
                <Event
                  key={`change-${e.changes.at(-1)!.id}`} icon={changeIcon(e.changes[0].what)} when={whenOf(e.changes[0].at)}
                  title={<><ChangeSentence changes={e.changes} />{inChat(e.changes[0].chat_id)}</>}
                />
              ))}
              <Created loop={loop} chat={inChat(activity.events.find(e => e.what === "created")?.chat_id)} />
            </ol>
          </div>
        </section>
        <aside aria-label="Settings" className="order-first border-b border-border @4xl:order-none @4xl:w-80 @4xl:shrink-0 @4xl:border-b-0 @4xl:border-l">
          <div className="px-4 py-6 @4xl:sticky @4xl:top-0">
            <ActivityApps
              loopId={loopId} activity={activity} hasBeenRead={loop.has_been_read} lastOutcome={loop.last_outcome} run={run && isLive(run) ? run : null} onShowApp={onShowApp}
              suggestions={suggestions}
              onChanged={() => { onLoopChanged(); return load() }}
            >
              <ActivitySettings loop={loop} onChanged={onLoopChanged} />
            </ActivityApps>
          </div>
        </aside>
      </div>
    </div>
  )
}

// ── The line ─────────────────────────────────────────────────────────────────

function Event({ icon: Icon, alert = false, first = false, last = false, when, title, children }: {
  /** Left out on Today, which is a moment and not an event. */
  icon?: IconComponent
  alert?: boolean
  first?: boolean
  last?: boolean
  when?: ReactNode
  title: ReactNode
  children?: ReactNode
}) {
  return (
    <li className="grid grid-cols-[28px_minmax(0,1fr)] gap-x-3">
      <span aria-hidden className="flex flex-col items-center">
        <span className={cn("w-px shrink-0", Icon ? "h-1" : "h-3.5", !first && "bg-border")} />
        {Icon ? (
          <span className="flex size-7 shrink-0 items-center justify-center rounded-full border border-border">
            <Icon size={14} strokeWidth={1.75} className={alert ? "text-destructive" : "text-muted-foreground"} />
          </span>
        ) : <span className="size-2 shrink-0 rounded-full bg-foreground" />}
        <span className={cn("w-px flex-1", !last && "bg-border")} />
      </span>
      {/* Every row is 36px, so words sit 16px apart inside an event. This makes
          it 32px to the next one, twice that, and 24px between bare titles. */}
      <div className={cn("min-w-0", children ? "pb-4" : "pb-2")}>
        <div className={cn(muted, "flex min-h-9 items-start gap-4 py-2")}>
          <div className="min-w-0 flex-1 text-pretty">{title}</div>
          {when}
        </div>
        {children}
      </div>
    </li>
  )
}

/** The part of a muted sentence that carries it. */
function Strong({ children }: { children: ReactNode }) {
  return <span className="text-foreground" style={{ fontVariationSettings: fontWeights.semibold }}>{children}</span>
}

function When({ children }: { children: ReactNode }) {
  return <span className="shrink-0 whitespace-nowrap text-right tabular-nums @xl:min-w-28">{children}</span>
}

const dateOf = (at: Date) => at.toLocaleDateString("en-US", { month: "short", day: "numeric" })
const whenOf = (iso: string) => <When>{formatDate(iso)}</When>

/** The next run and that it goes on after that, furthest away first. */
function Upcoming({ loop, now }: { loop: Loop; now: Date }) {
  const repeat = repeatValue(loop)
  if (repeat === "off" || !loop.next_run_at) return <Event first icon={IconCalendar} title="No scheduled runs" />
  const next = new Date(loop.next_run_at)
  return (
    <>
      <Event first icon={IconRepeat} title={`Then ${EVERY[repeat]}`} />
      <Event icon={IconCalendar} when={<When>{dateOf(next)}</When>} title={<><Strong>Next run</Strong> {until(next, now)}</>} />
    </>
  )
}

/** Where the line starts. A loop made in a chat says which; one made before
 *  chats were saved keeps a copy of its own. */
function Created({ loop, chat }: { loop: Loop; chat: ReactNode }) {
  const setup = loop.agent_state.setup as LoopSetup | undefined
  return (
    <Event last icon={IconFlag} when={whenOf(loop.created_at)} title={<><Strong>You</Strong> created this watchlist{chat}</>}>
      {setup && (
        <ActivityBox title="Setup chat">
          <div className="flex flex-col gap-4">
            {/* initial={false}: the messages draw at rest, not one by one. */}
            <AnimatePresence initial={false}>
              {setup.messages.map((m, i) => (
                <ChatMessage key={i} from={m.role}>
                  {m.content}
                  {m.plan && (
                    <span className={cn(typeClass("caption"), "block pt-1 text-muted-foreground")}>
                      Plan: {m.plan.apps.map(a => a.name).join(", ")}
                    </span>
                  )}
                </ChatMessage>
              ))}
            </AnimatePresence>
          </div>
        </ActivityBox>
      )}
    </Event>
  )
}

// ── What happened ────────────────────────────────────────────────────────────

const runIcon = (run: ActivityRun) =>
  run.status === "error" ? IconAlertCircle : run.kind === "reread" ? IconReload : IconBook

function RunSentence({ run }: { run: ActivityRun }) {
  const agent = <Strong>The agent</Strong>
  // Why is in the log: it's often the raw error.
  if (run.status === "error") return <>{agent} couldn&rsquo;t finish the run</>
  const n = run.findings_count
  const made = n ? <> and made <Strong>{plural(n, "finding")}</Strong></> : <> and made no findings</>
  if (run.kind === "reread") return <>{agent} went over <Strong>{plural(run.reviews, "stored review")}</Strong> again{made}</>
  if (!run.reviews) return <>{agent} checked for new reviews, but none had come in</>
  const unread = run.apps.filter(a => a.failed).reduce((sum, a) => sum + a.reviews, 0)
  if (unread === run.reviews) return <>{agent} found <Strong>{plural(unread, "new review")}</Strong> but couldn&rsquo;t read {unread === 1 ? "it" : "them"}</>
  return <>{agent} read <Strong>{plural(run.reviews - unread, "new review")}</Strong>{made}</>
}

const durationOf = (run: ActivityRun) => run.finished_at && formatDuration(run.started_at, run.finished_at)

/** The run that's going, with its steps. */
function CurrentRun({ run, unreachable }: { run: RunRecord; unreachable: boolean }) {
  const seconds = useRunSeconds(run, unreachable)
  // The steps under it have the counts.
  const label = activityOf(run)
  return (
    <Event
      icon={IconBook} when={<When>{clock(seconds)}</When>}
      title={<h3>{isLive(run) ? <><Strong>The agent</Strong> is {label.charAt(0).toLowerCase() + label.slice(1)}</> : label}</h3>}
    >
      <div className={cn(typeClass("body"), "mt-1 mb-2 overflow-hidden rounded-xl border border-border")}><LiveSteps run={run} /></div>
    </Event>
  )
}

/** The same as RunSentence, for a run that recorded how it ended. */
function EndedSentence({ run, findings }: { run: RunRecord; findings: number }) {
  const agent = <Strong>The agent</Strong>
  const reviews = run.result?.reviews_read ?? 0
  const read = <>read <Strong>{plural(reviews, "new review")}</Strong></>
  const made = findings ? <> and made <Strong>{plural(findings, "finding")}</Strong></> : <> and made no findings</>
  if (run.state === "stopped") return reviews ? <>{agent} {read} before you stopped the run</> : <><Strong>You</Strong> stopped the run before it read any reviews</>
  if (run.state === "interrupted") return reviews ? <>{agent} {read} before the run was cut short</> : <>{agent} was cut short before it read any reviews</>
  const too = sortedToo(run)
  if (too) return <>{agent} {too.map((part, i) => i % 2 ? <Strong key={i}>{part}</Strong> : part)}</>
  if (run.scope === "regroup") return run.state === "failed" ? <>{agent} couldn&rsquo;t sort the findings</> : <>{agent} sorted the findings into the table</>
  if (run.state === "failed") return <>{agent} couldn&rsquo;t finish the run</>
  if (reviews) return <>{agent} {read}{made}</>
  return run.apps.some(a => a.state !== "no_new_reviews")
    ? <>{agent} found no new reviews it could use</>
    : <>{agent} checked for new reviews, but none had come in</>
}

/** What a run missed. */
function Gaps({ run }: { run: RunRecord }) {
  return gapWords(run).map(words => <p key={words} className={cn(body, "max-w-prose py-2 text-pretty")}>{withStars(words)}</p>)
}

const changeIcon = (what: AppChange["what"]) => what === "removed" || what === "declined" ? IconMinus : IconPlus

function ChangeSentence({ changes }: { changes: AppChange[] }) {
  return (
    <>
      <Strong>You</Strong> {DID[changes[0].what]} <Strong>{listOf(changes.map(c => shortAppName(c.app_name)).reverse())}</Strong>
    </>
  )
}

const eventIcon: Record<LoopEvent["what"], IconComponent> = {
  schedule: IconRepeat, name: IconPencil, category: IconPencil, run: IconPlayerPlay, created: IconFlag,
}

function LoopEventSentence({ event }: { event: LoopEvent }) {
  const you = <Strong>You</Strong>
  if (event.what === "schedule") {
    return event.value === "off" ? <>{you} turned off scheduled runs</> : <>{you} scheduled a run <Strong>{EVERY[event.value!]}</Strong></>
  }
  if (event.what === "name") return <>{you} renamed this watchlist to <Strong>{event.value}</Strong></>
  if (event.what === "category") return <>{you} changed the category to <Strong>{event.value}</Strong></>
  return <>{you} started a run</>
}

/** "in a chat", where the last two words open it. */
function InChat({ onOpen }: { onOpen: () => void }) {
  return (
    <> in{" "}
      <button
        type="button" onClick={onOpen}
        className={cn(focusRing, "cursor-pointer rounded-sm underline decoration-border underline-offset-4 transition-colors duration-80 hover:text-foreground hover:decoration-current")}
      >
        a chat
      </button>
    </>
  )
}

// ── Findings ─────────────────────────────────────────────────────────────────

const FEW = 5

function Findings({ findings, openFinding, openFindingId }: OpenFindingProps & { findings: RunFinding[] }) {
  const [all, setAll] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const restRow = useRef<HTMLButtonElement>(null)
  const hover = useFluidHover(box, { axis: "y" })
  const still = useReducedMotion()
  if (!findings.length) return null
  const sorted = byScore(findings)
  // A row that hides one finding takes the room of that finding.
  const long = sorted.length > FEW + 1
  const first = long ? sorted.slice(0, FEW) : sorted
  const lit = hover.activeIndex === null ? undefined : sorted[hover.activeIndex]

  function toggle() {
    setAll(!all)
    // The row is about to move from under the pointer.
    hover.setActiveIndex(null)
    // It moves below what it showed, so the keyboard goes to the first of those.
    if (!all) requestAnimationFrame(() => box.current?.querySelectorAll("button")[FEW]?.focus({ preventScroll: true }))
  }

  const rowOf = (f: RunFinding, i: number) => {
    const id = openIdOf(f)
    return (
      <FindingRow
        key={id} finding={f} index={i} selected={id !== null && id === openFindingId}
        registerItem={hover.registerItem} onOpen={() => openFinding(f)}
      />
    )
  }
  return (
    <div ref={box} {...hover.handlers} className="relative -mx-2">
      {/* The open finding is lit already, so it takes no hover. */}
      <FluidHoverHighlight hover={hover} hidden={!!lit && openFindingId !== null && openIdOf(lit) === openFindingId} className="rounded-lg" />
      <ul>{first.map(rowOf)}</ul>
      {/* The run log's own motion (ui/accordion.tsx). Closing takes the rows
          above the button away, so it could end up off screen. */}
      <AnimatePresence initial={false} onExitComplete={() => restRow.current?.scrollIntoView({ block: "nearest" })}>
        {long && all && (
          <motion.ul
            className="overflow-hidden"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1, transition: still ? { duration: 0 } : { ...spring.fast, opacity: { duration: 0.06 } } }}
            exit={{ height: 0, opacity: 0, transition: still ? { duration: 0 } : { ...spring.fast.exit, opacity: { duration: 0.04 } } }}
            onUpdate={hover.measureItems}
          >
            {sorted.slice(FEW).map((f, i) => rowOf(f, FEW + i))}
          </motion.ul>
        )}
      </AnimatePresence>
      {/* Always after every finding, shown or not, so no two rows share a number. */}
      {long && <RestRow ref={restRow} open={all} count={sorted.length - FEW} index={sorted.length} registerItem={hover.registerItem} onClick={toggle} />}
    </div>
  )
}

interface RowProps {
  index: number
  registerItem: (index: number, element: HTMLElement | null) => void
}

const rowBox = cn("relative flex min-h-9 w-full cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 text-left", focusRingInset)

function FindingRow({ finding, selected, index, registerItem, onOpen }: RowProps & {
  finding: RunFinding
  selected: boolean
  onOpen: () => void
}) {
  const ref = useRef<HTMLButtonElement>(null)
  useRegisterFluidHoverItem(registerItem, index, ref)
  return (
    <li>
      <button ref={ref} type="button" onClick={onOpen} aria-pressed={selected} className={cn(rowBox, selected && "bg-active")}>
        <span className={cn(body, "min-w-0 flex-1 capitalize text-foreground")}>{displayName(finding.name)}</span>
        <FoundInIcons apps={finding.apps} />
        <OpportunityPotentialBadge score={finding.score} />
      </button>
    </li>
  )
}

/** The list's last row, built like the rows above it: the words sit where
 *  their names do. No chevron: on this tab that means an accordion. */
function RestRow({ ref, open, count, index, registerItem, onClick }: RowProps & {
  ref: RefObject<HTMLButtonElement | null>
  open: boolean
  count: number
  onClick: () => void
}) {
  useRegisterFluidHoverItem(registerItem, index, ref)
  return (
    <button ref={ref} type="button" aria-expanded={open} onClick={onClick} className={cn(muted, rowBox)}>
      {open ? "Show less" : `Show ${count} more`}
    </button>
  )
}
