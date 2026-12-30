"use client"

import { IconTriangleSquareCircle } from "@tabler/icons-react"
import type { BlockReviews } from "@/lib/charts"
import { AppIcon } from "@/components/app-icon"
import { ExportMenu, type ExportDoc } from "@/components/export-menu"
import { DetailRow, InsetDivider, PanelTop } from "@/components/finding-panel"
import { SectionTitle } from "@/components/section-title"
import { ReviewList } from "@/components/source-reviews"
import { fontWeights } from "@/lib/font-weight"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** Contents of the side peek for one block of the topics chart: the app, the
 *  topic and the reviews. Built from the finding panel's own pieces, so the
 *  two panels can't drift apart. The page keys it by block, so each one starts
 *  scrolled to the top. */
export function ChartReviews({
  appId, appName, topic, reviews, exportDoc, onClose,
}: BlockReviews & {
  exportDoc: ExportDoc
  onClose: () => void
}) {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <PanelTop onClose={onClose}>
        <ExportMenu doc={exportDoc} variant="secondary" />
      </PanelTop>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <section className="flex flex-col gap-2 px-5 py-6">
          <div className="flex items-center gap-2">
            <AppIcon appId={appId} appName={appName} className="size-6" decorative />
            <h2
              className={cn(typeClass("title"), "min-w-0 break-words")}
              style={{ fontVariationSettings: fontWeights.semibold }}
            >
              {appName}
            </h2>
          </div>
          <DetailRow icon={IconTriangleSquareCircle} label="Topic">
            <span className="flex items-center gap-1.5">
              <span aria-hidden className="size-2 shrink-0 rounded-[2px]" style={{ background: topic.color }} />
              {topic.name}
            </span>
          </DetailRow>
        </section>
        <InsetDivider />
        <section className="flex flex-col gap-2 px-5 py-6">
          <SectionTitle count={reviews.length}>App Store reviews</SectionTitle>
          <ReviewList reviews={reviews} appId={appId} />
        </section>
      </div>
    </div>
  )
}
