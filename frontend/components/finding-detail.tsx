"use client"

import { useEffect, useRef, useState } from "react"
import type { Finding, RowRating as RowRatingValue } from "@/lib/types"
import { exportFilename, findingMarkdown } from "@/lib/finding-export"
import { FindingPanel, PanelBoundary } from "@/components/finding-panel"

/** Contents of the side peek: one finding, with every app's reviews. */
export function FindingDetail({
  row, loopName, onClose, onShowApp, onRated,
}: {
  row: Finding
  /** For the export's footer. */
  loopName: string
  onClose: () => void
  onShowApp: (appName: string) => void
  onRated?: (rowId: number, rating: RowRatingValue | null) => void
}) {
  // When the row swaps in place and focus fell to the page, move focus to
  // the new row's title (the keyboard would otherwise sit on the body). Only
  // then: a click on another row in the table leaves focus on that row, and
  // taking it into the panel would pull the keyboard out of the table. Not on
  // first mount either, which is that same table click.
  const titleRef = useRef<HTMLHeadingElement>(null)
  const shownId = useRef(row.id)
  useEffect(() => {
    if (shownId.current === row.id) return
    shownId.current = row.id
    if (document.activeElement === document.body) titleRef.current?.focus()
  }, [row.id])

  // The panel's element: rating popovers stay inside it.
  const [panel, setPanel] = useState<HTMLDivElement | null>(null)

  // Keyed by row, so each row starts scrolled to the top with its rating
  // closed.
  return (
    <div ref={setPanel} className="flex flex-col h-full overflow-hidden">
      <PanelBoundary.Provider value={panel}>
        <FindingPanel
          key={row.id}
          row={row}
          titleRef={titleRef}
          exportDoc={{
            markdown: () => findingMarkdown(row, { loopName, exportedAt: new Date() }),
            filename: exportFilename(row.name),
          }}
          onClose={onClose}
          onShowApp={onShowApp}
          onRated={onRated}
        />
      </PanelBoundary.Provider>
    </div>
  )
}
