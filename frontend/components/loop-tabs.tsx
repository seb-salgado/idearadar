"use client"

import { preloadActivity, preloadCharts, preloadOn } from "@/components/lazy-parts"
import { Badge } from "@/components/ui/badge"
import { TabsSubtle, TabsSubtleItem, TabsSubtlePanel } from "@/components/ui/tabs-subtle"
import type { LoopTab } from "@/lib/place"

const TABS: Array<{ id: LoopTab; label: string }> = [
  { id: "findings", label: "Findings" },
  { id: "charts", label: "Insights" },
  { id: "activity", label: "Activity" },
]

// TabsSubtleItem builds `id="loop-tab-N"` / `aria-controls="loop-panel-N"` from
// this, and TabsSubtlePanel builds the matching `id`/`aria-labelledby`. Shared
// here so the two halves cannot drift apart.
const ID_PREFIX = "loop"

const indexOf = (tab: LoopTab) => TABS.findIndex(t => t.id === tab)

/**
 * Row under the topbar: underline tabs, as Attio's record tabs (Activity /
 * Emails 73). Exactly 48px, its bottom border inside the 48, like the topbar
 * and the table's toolbar under it. The first label starts at 16px, the same
 * edge as the loop title above and the table's count, checkboxes and group
 * chevrons below (PAGE_INSET in grouped-data-table.tsx). The hover boxes hang
 * 10px outside the labels, the same boxes and gaps as the toolbar's.
 *
 * The list hangs 1px over the row's border (-mb-px), so the selected tab's
 * 2px line covers the border rather than sitting on top of it.
 */
export function LoopTabs({
  tab, onTabChange, counts = {}, holding = {},
}: {
  tab: LoopTab
  onTabChange: (tab: LoopTab) => void
  /** Shown as a count chip after the label, once known. */
  counts?: Partial<Record<LoopTab, number>>
  /** The count expected while it's still to come: its room is held, unseen, so
   *  the tabs after it don't move when it lands. None for 0, which has no chip. */
  holding?: Partial<Record<LoopTab, number>>
}) {
  return (
    <div className="h-12 shrink-0 flex items-stretch px-4 border-b border-border" {...preloadOn(preloadCharts, preloadActivity)}>
      <TabsSubtle
        variant="line"
        selectedIndex={indexOf(tab)}
        onSelect={i => onTabChange(TABS[i].id)}
        idPrefix={ID_PREFIX}
        className="-mb-px"
      >
        {TABS.map((t, i) => {
          const count = counts[t.id]
          const chip = count ?? holding[t.id]
          return (
            <TabsSubtleItem
              key={t.id}
              index={i}
              label={t.label}
              // Said "Findings, 17": the label and chip would run together.
              aria-label={count === undefined ? undefined : `${t.label}, ${count}`}
              trailing={!chip ? undefined : (
                // As wide as its number, never padded out to a fixed width.
                <span className={count === undefined ? "invisible flex" : "flex"} aria-hidden={count === undefined || undefined}>
                  <Badge variant="count" size="compact">{chip}</Badge>
                </span>
              )}
            />
          )
        })}
      </TabsSubtle>
    </div>
  )
}

/**
 * The panel a tab points at. Both are always rendered — an `aria-controls`
 * whose target only exists while that tab is selected is the same dangling
 * reference it was before, just harder to notice.
 *
 * Only the contents are conditional, which TabsSubtlePanel already does:
 * FindingsTable still unmounts on the way to another tab, so the filter and
 * collapse state that page.tsx holds on its behalf still has to live there.
 */
export function LoopTabPanel({
  tab, current, className, children,
}: {
  tab: LoopTab
  current: LoopTab
  className?: string
  children: React.ReactNode
}) {
  const selected = tab === current
  return (
    <TabsSubtlePanel
      index={indexOf(tab)}
      selectedIndex={indexOf(current)}
      idPrefix={ID_PREFIX}
      // Layout classes only while selected. The `hidden` attribute that
      // TabsSubtlePanel sets is a UA-stylesheet rule, so an author `flex` /
      // `flex-1` here would outrank it and leave the unselected panel holding
      // a share of the column as an empty box.
      className={selected ? className : undefined}
    >
      {children}
    </TabsSubtlePanel>
  )
}
