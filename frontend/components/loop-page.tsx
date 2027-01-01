"use client"

import { useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from "react"
import { IconDownload, IconMail, IconMailOpened } from "@tabler/icons-react"
import type { ColumnFiltersState } from "@tanstack/react-table"
import { AddApp } from "@/components/add-app"
import { AppTopbar } from "@/components/app-topbar"
import { ChartReviews } from "@/components/chart-reviews"
import type { PaletteApp, PaletteTarget } from "@/components/command-palette"
import { downloadMarkdown } from "@/components/export-menu"
import { FindingDetail } from "@/components/finding-detail"
import { useDisplayOptions } from "@/components/findings-display"
import { FindingsTable } from "@/components/findings-table"
import { FirstRun } from "@/components/first-run"
import { GroupingNotice } from "@/components/grouping-notice"
import { ActivityTab, ChartsTab, usePreloadRest } from "@/components/lazy-parts"
import { LoopTabPanel, LoopTabs } from "@/components/loop-tabs"
import { ProblemLine } from "@/components/problem-line"
import { SidePeek } from "@/components/side-peek"
import { SuggestedAppPanel, SuggestedApps, SuggestedInSettings } from "@/components/suggested-apps"
import { TryAgain } from "@/components/try-again"
import type { CommandMenuItemData } from "@/components/ui/command-menu"
import { openIdOf } from "@/lib/activity"
import {
  addApp, fetchAppsStatus, fetchChartData, fetchFindings, fetchGroupingStatus, markPeopleSeen, markPersonSeen,
} from "@/lib/api"
import { seedIconCache } from "@/lib/app-icons"
import { blockKey, blockReviews, type OpenInsight } from "@/lib/charts"
import {
  batchFilename, chartReviewsMarkdown, exportFilename, findingMarkdown, findingsMarkdown,
} from "@/lib/finding-export"
import { scoreGroupKey } from "@/lib/opportunity-score"
import type { LoopTab } from "@/lib/place"
import { readLastCount, saveLastCount } from "@/lib/last-count"
import type { LoopEdit } from "@/lib/loop-edit"
import { isGone, problemOf, type Problem } from "@/lib/refused"
import { emptyFindings } from "@/lib/run-text"
import type { Runs } from "@/lib/runs"
import { rememberOpened } from "@/lib/search"
import { useSuggestedApps } from "@/lib/suggested-apps"
import { typeClass } from "@/lib/type-scale"
import type { ChartData, Finding, GroupingStatus, Loop, RepeatValue, RowRating, RunFinding } from "@/lib/types"
import { cn } from "@/lib/utils"

/** `ids` that are still in `present`. The same set when none have gone. */
function keepOnly(ids: Set<number>, present: number[]): Set<number> {
  const here = new Set(present)
  const kept = [...ids].filter(id => here.has(id))
  return kept.length === ids.size ? ids : new Set(kept)
}

/** The table's filter for one app. */
const only = (appName: string): ColumnFiltersState => [{ id: "app", value: { kind: "options", values: [appName] } }]

export interface LoopPageHandle {
  /** Show a ⌘K result of this loop. */
  open: (target: PaletteTarget) => void
}

/**
 * One loop: its top bar, its tabs and their side panel. Mounted by loop id, so
 * nothing of one loop is ever on screen, or acted on, under another's name.
 */
export function LoopPage({
  ref, loop, loops, tab, shown, opening, runs, chatIds,
  onTab, onRun, onStop, onRepeatChange, onOpenLoop, onOpenChat, onLoopChanged, onApps, onChecked,
}: {
  ref: Ref<LoopPageHandle>
  loop: Loop
  loops: Loop[]
  tab: LoopTab
  /** False while a chat is on screen, which keeps the filters and open panels. */
  shown: boolean
  /** The ⌘K result this loop was opened for. */
  opening: PaletteTarget | null
  runs: Runs
  chatIds: number[]
  onTab: (tab: LoopTab) => void
  /** These three reject when the server refuses. */
  onRun: (price: number, edit: LoopEdit | null) => Promise<unknown>
  onStop: (runId: string) => Promise<unknown>
  onRepeatChange: (repeat: RepeatValue, price?: number) => Promise<unknown>
  onOpenLoop: (loopId: number) => void
  onOpenChat: (chatId: number) => void
  onLoopChanged: () => void
  onApps: (loopId: number, apps: PaletteApp[]) => void
  /** Whether rows are ticked, while their bar is on screen. */
  onChecked: (any: boolean) => void
}) {
  const loopId = loop.id
  /** This loop's run, while it's going. */
  const loopRun = runs.live?.loop_id === loopId ? runs.live : null
  /** The same, or the one that ended while the app was open. */
  const latest = runs.latest?.loop_id === loopId ? runs.latest : null

  // Findings tab: one row per unmet need, whichever apps it was found in. The
  // Insights tab draws the ones found in 2+ apps from the same list.
  const [rows, setRows] = useState<Finding[]>([])
  /** Which last run the findings on screen follow. Undefined until they're in. */
  const [loaded, setLoaded] = useState<string | undefined>(undefined)
  const [loadProblem, setLoadProblem] = useState<Problem | null>(null)
  // The review topics. Undefined until a loop's data is in, null when they
  // couldn't load.
  const [charts, setCharts] = useState<ChartData | null | undefined>(undefined)
  // What the Insights tab's panel shows: a need, by id for the same reason
  // as a row below, or a topic block's reviews.
  const [openInsight, setOpenInsight] = useState<OpenInsight | null>(null)
  const openNeed = openInsight?.kind === "need" ? rows.find(r => r.id === openInsight.id) ?? null : null
  const openBlock = openInsight?.kind === "topic" ? openInsight.block : null
  const [grouping, setGrouping] = useState<GroupingStatus | null>(null)
  // The open row, by id: a reload swaps in the fresh row, and a row that is
  // gone after a run closes the panel instead of showing stale data.
  const [selectedRowId, setSelectedRowId] = useState<number | null>(opening?.kind === "finding" ? opening.id : null)
  const selectedRow = rows.find(r => r.id === selectedRowId) ?? null
  // The Activity tab's own open finding, so opening one there stays there.
  // One that a re-read replaced isn't in the table, and brings its own details.
  const [activityFinding, setActivityFinding] = useState<RunFinding | null>(null)
  const activityRowId = activityFinding?.finding_id ?? null
  const activityRow = rows.find(r => r.id === activityRowId) ?? activityFinding?.detail ?? null
  // For loadData, which reads them without reloading when a panel changes.
  const onScreen = useRef<{ open: Array<number | null>; rows: Finding[] }>({ open: [], rows: [] })
  useEffect(() => {
    onScreen.current = { open: [selectedRowId, activityRowId, openNeed?.id ?? null], rows }
  }, [selectedRowId, activityRowId, openNeed?.id, rows])
  // Browser-side filters, search and collapsed groups live here, not in
  // FindingsTable: the table unmounts whenever another tab is selected, and
  // state inside it would die with it.
  const [columnFilters, setColumnFilters] = useState<ColumnFiltersState>(opening?.kind === "app" ? only(opening.appName) : [])
  const [search, setSearch] = useState("")
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())
  // Grouping and visible columns. Unlike the filters above, these are a
  // viewing preference rather than data about one loop, so they are kept in
  // the browser.
  const [display, setDisplay] = useDisplayOptions()
  const [appIconUrls, setAppIconUrls] = useState<Record<string, string | null>>({})
  const [appNames, setAppNames] = useState<Record<string, string>>({})
  // Rows ticked for a batch action. Cleared whenever what the table shows
  // changes (a filter, the search, another tab), so a batch action
  // never reaches a row that is out of sight.
  const [checkedRows, setCheckedRows] = useState<Set<number>>(new Set())
  /** Why the last thing pressed in the top bar did nothing. */
  const [problem, setProblem] = useState<Problem | null>(null)
  const suggestions = useSuggestedApps(loop, onLoopChanged, err => setProblem(err === null ? null : problemOf(err)))
  // The suggested app whose reviews are open, and the tab they were opened on.
  // An answer takes the app off the list, which closes them, for good: Undo
  // brings back the app, not the panel.
  const [reviewing, setReviewing] = useState<{ tab: LoopTab; appId: string } | null>(null)
  const reviewed = reviewing?.tab === tab ? suggestions.apps.find(a => a.app_id === reviewing.appId) : undefined
  if (reviewing && !suggestions.apps.some(a => a.app_id === reviewing.appId)) setReviewing(null)
  const showReviews = (appId: string) => setReviewing({ tab, appId })
  const [prevTab, setPrevTab] = useState(tab)
  if (tab !== prevTab) {
    setPrevTab(tab)
    setCheckedRows(new Set())
  }
  const anyChecked = shown && checkedRows.size > 0
  useEffect(() => {
    onChecked(anyChecked)
    return () => onChecked(false)
  }, [anyChecked, onChecked])

  // What the loop's last run is, and that it's over: the findings follow it.
  const last = loop.latest_run
  const runKey = `${last?.id} ${!!last && ["starting", "running", "stopping"].includes(last.state)}`
  const [prevRunKey, setPrevRunKey] = useState(runKey)
  if (runKey !== prevRunKey) {
    setPrevRunKey(runKey)
    setProblem(null)
  }
  /** The result to mark opened once its row is here. */
  const markOnLoad = useRef(opening)

  // Loads can overlap (a rating, a run finishing), and responses don't arrive in
  // the order they were asked for, so only the newest one is applied.
  const loadRequest = useRef(0)

  const loadData = useCallback(() => {
    const req = ++loadRequest.current
    // On their own: the charts are one tab, and neither waiting for them nor a
    // failure there should hold up the Findings table.
    fetchChartData(loopId).catch(() => null).then(newCharts => {
      if (req !== loadRequest.current) return
      setCharts(newCharts)
      // A run can move a block's reviews elsewhere, which closes its panel.
      // Forgotten too, as a dropped need is below.
      setOpenInsight(open => open?.kind === "topic" && !blockReviews(open.block, newCharts?.apps ?? []) ? null : open)
    })
    Promise.all([fetchFindings(loopId), fetchAppsStatus(loopId), fetchGroupingStatus(loopId)])
      .then(([loadedRows, apps, status]) => {
        let newRows = loadedRows
        if (req !== loadRequest.current) return
        // A ⌘K result from another loop is open now that its rows are here: it
        // is marked opened, as a click in the table would.
        const target = markOnLoad.current
        if (target) {
          markOnLoad.current = null
          const id = target.kind === "finding" ? target.id : null
          if (id !== null && newRows.some(r => r.id === id && r.is_new)) {
            newRows = newRows.map(r => (r.id === id ? { ...r, is_new: false } : r))
            markPersonSeen(id).catch(err => console.error("Marking the row seen failed", err))
          }
        }
        // A row the user just marked "not an opportunity" is no longer listed, but
        // its open panel stays (with Clear to undo) until the user closes it.
        const { open, rows: shownRows } = onScreen.current
        setLoaded(runKey)
        setLoadProblem(null)
        const ratedOut = shownRows.filter(r => open.includes(r.id) && r.score === 0 && !newRows.some(n => n.id === r.id))
        setRows(ratedOut.length ? [...newRows, ...ratedOut] : newRows)
        // A run can drop ticked rows too; they leave the selection with it.
        setCheckedRows(prev => keepOnly(prev, newRows.map(r => r.id)))
        // A run can drop the open need, which closes the panel. Forget it too,
        // or a later run that brings it back would pop the panel open on its own.
        setOpenInsight(open => open?.kind === "need" && ![...newRows, ...ratedOut].some(r => r.id === open.id) ? null : open)
        setGrouping(status)
        // A finding can include an app since dropped from the loop, which the
        // list below doesn't have, so its icon comes with the finding.
        seedIconCache(Object.fromEntries(newRows.flatMap(r => r.apps.map(a => [a.app_id, a.icon_url]))))
        const seeds = Object.fromEntries(apps.map(a => [a.app_id, a.icon_url ?? null]))
        seedIconCache(seeds)
        setAppIconUrls(seeds)
        setAppNames(Object.fromEntries(apps.map(a => [a.app_id, a.app_name])))
        onApps(loopId, apps.filter(a => a.status === "active"))
      })
      .catch(err => {
        if (req !== loadRequest.current) return
        // Deleted, here or in another window: the list without it closes this page.
        if (isGone(err)) onLoopChanged()
        else setLoadProblem(problemOf(err))
      })
  }, [loopId, runKey, onApps, onLoopChanged])

  useEffect(() => { loadData() }, [loadData])
  usePreloadRest(loaded !== undefined)
  // Tried again until it's in. Not while the server is away: that's news when
  // it's back.
  useEffect(() => {
    if (!loadProblem || runs.unreachable) return
    const timer = setTimeout(loadData, 3000)
    return () => clearTimeout(timer)
  }, [loadProblem, runs.unreachable, loadData])

  // The loop's last run says why the table is empty.
  const { need: needRun } = runs
  const lastRunId = last?.id ?? null
  useEffect(() => { if (lastRunId) needRun([lastRunId]) }, [lastRunId, needRun])
  const lastRun = lastRunId ? runs.get(lastRunId) : null
  /** A run just ended, and what it found is on its way. */
  const settling = loaded !== runKey || (latest !== null && latest.id > (lastRunId ?? ""))
  const trouble = runs.unreachable ? null : loadProblem ?? (lastRunId ? runs.problems[lastRunId] ?? null : null)

  // Opening a finding, on any tab, clears its "new reviews
  // since you last looked" marker: on screen at once, saved behind. A failed
  // save puts the marker back, so the screen doesn't keep showing a state that
  // isn't stored.
  const markOpened = useCallback((rowId: number) => {
    rememberOpened(rowId)
    if (!rows.find(r => r.id === rowId)?.is_new) return
    setRows(prev => prev.map(r => (r.id === rowId ? { ...r, is_new: false } : r)))
    markPersonSeen(rowId).catch(err => {
      console.error("Marking the row seen failed", err)
      setRows(prev => prev.map(r => (r.id === rowId ? { ...r, is_new: true } : r)))
    })
  }, [rows])

  const openRow = useCallback((rowId: number) => {
    setReviewing(null)
    setSelectedRowId(rowId)
    markOpened(rowId)
  }, [markOpened])

  // Many rows marked opened (or new again) at once: the batch bar's action. On screen at once, saved behind; a failed save reloads, so the
  // screen goes back to what is stored.
  const markRows = useCallback((rowIds: number[], seen: boolean) => {
    const ids = new Set(rowIds)
    const changing = rows.filter(r => ids.has(r.id) && r.is_new === seen).map(r => r.id)
    if (!changing.length) return
    const now = new Set(changing)
    setRows(prev => prev.map(r => (now.has(r.id) ? { ...r, is_new: !seen } : r)))
    markPeopleSeen(changing, seen).catch(err => {
      console.error("Marking rows failed", err)
      loadData()
    })
  }, [rows, loadData])

  // The user changed a row's level: its panel shows it at once. Then a load brings everything that follows from it in
  // line: its group in the table, and the needs on the Insights tab.
  const applyRating = useCallback((rowId: number, rating: RowRating) => {
    setRows(prev => prev.map(r => (r.id === rowId ? { ...r, rating, score: rating.level } : r)))
    loadData()
  }, [loadData])

  // A row scored 0 is not an opportunity, so the table never shows it. Only
  // The user's own "not an opportunity" puts one in `rows`, while its panel is open.
  const tableRows = useMemo(() => rows.filter(r => r.score !== 0), [rows])
  // Read once: the page is a new one for each loop. Two digits when unknown.
  const [lastCount] = useState(() => readLastCount(loopId))
  useEffect(() => { if (loaded !== undefined) saveLastCount(loopId, tableRows.length) }, [loopId, loaded, tableRows.length])

  // An app's chip, in the finding panel or ⌘K: the Findings tab with that app's
  // findings and nothing else narrowing them, so the search and the other
  // filters go. Groups holding any of them are expanded, or the filter could
  // land on a list of closed headers.
  function showApp(appName: string) {
    const found = tableRows.filter(r => r.apps.some(a => a.app_name === appName))
    const keys = new Set(found.flatMap(r => [scoreGroupKey(r.score), ...r.apps.filter(a => a.app_name === appName).map(a => `app:${a.app_id}`)]))
    setCollapsed(prev => new Set([...prev].filter(key => !keys.has(key))))
    onTab("findings")
    setSearch("")
    setColumnFilters(only(appName))
    setCheckedRows(new Set())
  }

  // A ⌘K result in this loop. One in another loop is `opening` there.
  useImperativeHandle(ref, () => ({
    open(target) {
      onTab("findings")
      if (target.kind === "finding") openRow(target.id)
      else if (target.kind === "app") showApp(target.appName)
    },
  }))

  /** For the top bar, which has no room to say what went wrong. */
  async function inTopbar(what: Promise<unknown>) {
    setProblem(null)
    await what.catch(err => setProblem(problemOf(err)))
  }

  // The selection bar's actions (chat 2026-10-28, on DataTable's bar since
  // 2026-11-23). The table hands over what is ticked in its own order, so a
  // download reads top to bottom like the table.
  const exportCtx = () => ({ loopName: loop.name, exportedAt: new Date() })
  const findingsActions = (items: Finding[]): CommandMenuItemData[] => {
    // One action that flips: anything new in the selection can be marked
    // opened; with nothing new, it can be marked new again.
    const anyNew = items.some(r => r.is_new)
    return [
      {
        value: "mark",
        label: anyNew ? "Mark as opened" : "Mark as new",
        icon: anyNew ? IconMailOpened : IconMail,
        onSelect: () => markRows(items.map(r => r.id), anyNew),
      },
      {
        value: "download",
        label: "Download",
        icon: IconDownload,
        onSelect: () => items.length === 1
          ? downloadMarkdown(findingMarkdown(items[0], exportCtx()), exportFilename(items[0].name))
          : downloadMarkdown(findingsMarkdown(items, exportCtx()), batchFilename(loop.name, items.length, "findings")),
      },
    ]
  }

  const openReviews = useMemo(
    () => openBlock && blockReviews(openBlock, charts?.apps ?? []),
    [openBlock, charts],
  )

  // The open finding: the same panel on every tab, each with its own.
  const openFinding = tab === "findings" ? selectedRow : tab === "activity" ? activityRow : openNeed
  const closeFinding = () => {
    if (tab === "findings") setSelectedRowId(null)
    else if (tab === "activity") setActivityFinding(null)
    else setOpenInsight(null)
  }

  // What the side peek shows on the current tab, if anything.
  const peek =
    reviewed ? {
      label: "App to add",
      close: () => setReviewing(null),
      content: <SuggestedAppPanel loop={loop} suggestions={suggestions} app={reviewed} onShow={showReviews} onClose={() => setReviewing(null)} />,
    } : openFinding ? {
      label: "Finding details",
      close: closeFinding,
      content: (
        <FindingDetail
          row={openFinding}
          loopName={loop.name}
          onClose={closeFinding}
          onShowApp={appName => { closeFinding(); showApp(appName) }}
          onRated={openFinding.id < 0 ? undefined : applyRating}
        />
      ),
    } : tab === "charts" && openBlock && openReviews ? {
      label: "Reviews",
      close: () => setOpenInsight(null),
      content: (
        <ChartReviews
          key={blockKey(openBlock)}
          {...openReviews}
          exportDoc={{
            markdown: () => chartReviewsMarkdown(openReviews, exportCtx()),
            filename: exportFilename(`${openReviews.appName} ${openReviews.topic.name}`),
          }}
          onClose={() => setOpenInsight(null)}
        />
      ),
    } : null

  const strip = runs.unreachable ? problemOf(null) : tableRows.length ? problem ?? loadProblem : problem
  const noApps = !loop.curated_apps.length
  const sortPrice = grouping?.ungrouped ? grouping.regroup : null
  const sortAgain = lastRun && sortPrice && (
    <TryAgain sort={sortPrice} run={lastRun} onStarted={runs.put} onStale={loadData} onOpenLoop={onOpenLoop} />
  )
  const words = noApps ? "Add an app to start." : loaded === undefined || lastRun === undefined ? null : emptyFindings(lastRun, rows.length > 0)

  if (!shown) return null
  return (
    <>
        <AppTopbar
          loop={loop}
          apps={loop.curated_apps.map(id => ({ id, name: appNames[id] ?? loop.app_names[id] ?? id, icon_url: appIconUrls[id] ?? null }))}
          loops={loops}
          live={runs.live}
          unreachable={runs.unreachable}
          onRun={onRun}
          onStop={() => inTopbar(loopRun ? onStop(loopRun.id) : Promise.resolve())}
          onShowRun={() => onTab("activity")}
          onOpenLoop={onOpenLoop}
          onRepeatChange={(repeat, price) => price === undefined ? inTopbar(onRepeatChange(repeat)) : onRepeatChange(repeat, price)}
        />

        {/* Every finding, before search and filters. A watchlist that never ran
            has none to wait for. */}
        <LoopTabs
          tab={tab}
          onTabChange={onTab}
          counts={tableRows.length ? { findings: tableRows.length } : {}}
          holding={!tableRows.length && loaded === undefined && last ? { findings: lastCount ?? 10 } : {}}
        />

        <ProblemLine problem={strip} onOpenLoop={onOpenLoop} className="shrink-0 border-b border-border px-4 py-2" />

        {/* Not during a run: its findings are unsorted until its last step.
            An empty table says it itself. */}
        {tab !== "activity" && !loopRun && !settling && grouping && tableRows.length > 0 && (
          <GroupingNotice ungrouped={grouping.ungrouped}>{sortAgain}</GroupingNotice>
        )}

        {tab !== "activity" && <SuggestedApps loop={loop} suggestions={suggestions} onReviews={showReviews} />}

        <LoopTabPanel tab="findings" current={tab} className="flex flex-1 overflow-hidden">
          {tableRows.length > 0 ? <FindingsTable
            rows={tableRows}
            selectedId={selectedRowId}
            onSelect={row => openRow(row.id)}
            search={search}
            onSearchChange={s => { setSearch(s); setCheckedRows(new Set()) }}
            columnFilters={columnFilters}
            onColumnFiltersChange={f => { setColumnFilters(f); setCheckedRows(new Set()) }}
            collapsed={collapsed}
            onCollapsedChange={setCollapsed}
            display={display}
            onDisplayChange={setDisplay}
            checked={checkedRows}
            onCheckedChange={setCheckedRows}
            selectionActions={findingsActions}
            appIconUrls={appIconUrls}
          /> : loopRun || (loaded !== undefined && settling && !loadProblem) ? <FirstRun /> : (words || trouble) && (
            <div className="flex min-w-0 flex-1 flex-col items-center gap-3 px-4 pt-20 text-center">
              {trouble ? <ProblemLine problem={trouble} className="justify-center" />
                : <p className={cn(typeClass("body"), "text-pretty text-muted-foreground")}>{words}</p>}
              {!trouble && (noApps ? (
                <AddApp
                  trigger="primary" listed={[]} disabled={false}
                  onAdd={app => inTopbar(addApp(loopId, app.id, app.name).finally(onLoopChanged))}
                />
              ) : sortAgain)}
            </div>
          )}
        </LoopTabPanel>

        <LoopTabPanel tab="charts" current={tab} className="flex flex-1 overflow-hidden">
          <ChartsTab
            rows={tableRows}
            // Not before the findings: it draws both, and would say there are none.
            charts={loaded === undefined ? undefined : charts}
            oneApp={loop.curated_apps.length === 1}
            openNeedId={openNeed?.id ?? null}
            openBlock={openBlock}
            // A second click on the open need or block closes its panel.
            onNeed={id => {
              setReviewing(null)
              if (id === openNeed?.id) return setOpenInsight(null)
              setOpenInsight({ kind: "need", id })
              markOpened(id)
            }}
            onBlock={block => {
              setReviewing(null)
              setOpenInsight(openBlock && blockKey(openBlock) === blockKey(block) ? null : { kind: "topic", block })
            }}
          />
        </LoopTabPanel>

        <LoopTabPanel tab="activity" current={tab} className="flex flex-1 overflow-hidden">
          <ActivityTab
            loop={loop}
            suggestions={<SuggestedInSettings loop={loop} suggestions={suggestions} onReviews={showReviews} />}
            rows={rows}
            run={latest}
            unreachable={runs.unreachable}
            onStarted={runs.put} onOpenLoop={onOpenLoop} onLoopChanged={onLoopChanged}
            chatIds={chatIds}
            onOpenChat={onOpenChat}
            onShowApp={appId => {
              const name = tableRows.flatMap(r => r.apps).find(a => a.app_id === appId)?.app_name
              if (name) showApp(name)
            }}
            openFinding={finding => {
              setReviewing(null)
              setActivityFinding(finding)
              if (finding.finding_id !== null) markOpened(finding.finding_id)
            }}
            openFindingId={activityFinding && activityRow ? openIdOf(activityFinding) : null}
          />
        </LoopTabPanel>

        {/* Floats over the whole canvas, top bar included. Keyed by tab:
            each tab has its own, so a tab switch swaps it at once rather
            than sliding one out and the other in, and coming back finds
            the tab's panel as it was left. */}
        <SidePeek
          key={tab}
          open={!!peek}
          onClose={() => peek?.close()}
          label={peek?.label ?? ""}
        >
          {peek?.content}
        </SidePeek>
      </>
  )
}
