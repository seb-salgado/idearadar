"use client"

import { useCallback, useId, useRef, useState, type ReactNode } from "react"
import { IconArrowUpRight } from "@tabler/icons-react"
import type { SourceReview } from "@/lib/types"
import { highlight, previewStart } from "@/lib/highlight"
import { Tooltip } from "@/components/ui/tooltip"
import { formatDay } from "@/lib/format"
import { focusRing } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { useSurface } from "@/lib/surface-context"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"
import { FilledStar } from "@/components/star-range"

/**
 * Where a review can be read on the App Store. Apple has no page per review:
 * the RSS feed the scraper reads gives each review an id, but its only link
 * is the app's review page, and apps.apple.com has no URL that opens one
 * review. So every review links to the app's Ratings & Reviews page.
 */
function appReviewsUrl(appId: string, country?: string | null): string {
  return `https://apps.apple.com/${country ?? "us"}/app/id${appId}?see-all=reviews`
}

/** The app's App Store page. */
export function appStoreUrl(appId: string): string {
  return `https://apps.apple.com/us/app/id${appId}`
}

/** Quotes found word for word in none of the reviews, in English or as written. */
export function unmatchedQuotes(reviews: SourceReview[], quotes: string[]): string[] {
  const found = reviews.flatMap(r => [r.title, r.body, r.original?.title, r.original?.body])
    .map(text => highlight(text ?? "", quotes).found)
  return quotes.filter((_, i) => !found.some(f => f[i]))
}

/** A review's stars, as the iOS App Store draws them: Tabler's filled star,
 *  the charts' yellow for the rating, the rest solid in --selected (light gray in light
 *  mode, mid gray in dark), so the row of five keeps
 *  its length and an empty star reads as empty, not as an outline. */
function StarRating({ rating }: { rating: number | null }) {
  if (rating == null) return null
  const n = Math.min(5, Math.max(0, Math.round(rating)))
  return (
    <span role="img" aria-label={`${n} out of 5 stars`} className="inline-flex shrink-0 items-center gap-px">
      {Array.from({ length: 5 }, (_, i) => (
        <FilledStar key={i} size={13} className={i < n ? "text-[color:var(--star)]" : "text-selected"} />
      ))}
    </span>
  )
}

/** Text that is itself the link to a page outside the app (Linear and
 *  Attio's pattern): at rest no arrow; on hover or keyboard focus the text
 *  goes to foreground and Tabler's arrow-up-right (16px, 1.75 stroke) shows
 *  right after it. The arrow's space is always there, so nothing moves:
 *  - default: inline after the last word, glued to it so it never wraps
 *    onto a line of its own (a title that wraps);
 *  - `overlay`: the arrow hangs past the text's end, over what follows
 *    (a right-aligned date, whose edge must not move).
 *  The arrow's drawn edge sits ~5px after the last letter: its glyph starts
 *  4.7px into the 16px box.
 *  4px of padding above and below, taken back by the margin, make a 16px line
 *  24px high to press. */
export function ExternalTextLink({
  href, label, tooltip, children, overlay = false, className,
}: {
  href: string
  /** The link's spoken name, which says where it goes. It contains the
   *  visible text, so voice control finds it by what it shows. */
  label: string
  tooltip: string
  children: string
  overlay?: boolean
  className?: string
}) {
  const arrowClass = cn(
    "shrink-0 opacity-0 transition-opacity duration-80",
    "group-hover/link:opacity-100 group-focus-visible/link:opacity-100",
  )
  const arrow = (extra?: string) => <IconArrowUpRight aria-hidden size={16} strokeWidth={1.75} className={cn(arrowClass, extra)} />

  let content: ReactNode
  if (overlay) {
    content = <>{children}{arrow("absolute left-full top-1/2 -translate-y-1/2")}</>
  } else {
    const text = children.trimEnd()
    const cut = text.lastIndexOf(" ") + 1
    content = (
      <>
        {text.slice(0, cut)}
        <span className="whitespace-nowrap">
          {text.slice(cut)}
          {arrow("inline-block align-[-3px]")}
        </span>
      </>
    )
  }

  return (
    <Tooltip content={tooltip}>
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={label}
        className={cn(
          focusRing,
          "group/link -my-1 rounded-sm py-1 transition-colors duration-80 hover:text-foreground focus-visible:text-foreground",
          overlay && "relative",
          className,
        )}
      >
        {content}
      </a>
    </Tooltip>
  )
}

/** The "… more" / "less" of a clamped review, in muted text (chat
 *  2026-12-17: not the accent, nothing link-like): still a real button, for
 *  the keyboard and screen readers, with the focus ring and the text's step to
 *  foreground on hover. Body size, no padding, so its text sits on the review's
 *  own lines and left edge; the `after` box makes it 24px high to press. */
const toggleClass = cn(
  typeClass("body"),
  focusRing,
  "relative rounded-sm text-muted-foreground transition-colors duration-80 hover:text-foreground",
  "after:absolute after:inset-x-0 after:-inset-y-0.5",
)

function PanelReview({ review, appId, named }: { review: SourceReview; appId: string; named?: string | null }) {
  const [open, setOpen] = useState(false)
  const [overflows, setOverflows] = useState(false)
  // A review in another language shows in English until its original is asked for.
  const [asWritten, setAsWritten] = useState(false)
  const { title, body } = (asWritten && review.original) || review
  // Clamped, a review that's here for naming an app starts where it does.
  const start = named && !open ? previewStart(body, named) : 0
  const bodyId = useId()
  // "more" and "less" are two buttons in two places, so the one that takes
  // over gets the focus the clicked one had (only after a toggle).
  const moveFocus = useRef(false)
  const takeFocus = useCallback((el: HTMLButtonElement | null) => {
    if (el && moveFocus.current) {
      moveFocus.current = false
      el.focus()
    }
  }, [])
  const toggle = () => {
    moveFocus.current = true
    setOpen(o => !o)
  }
  // The panel's surface, behind "… more" so it covers the clamped line's end.
  const surface = useSurface()

  // A ref callback rather than an effect: it runs once the paragraph is in the
  // DOM, so it can measure how the text really wrapped, and setting state from
  // it is what this repo's lint allows (it rejects setState inside an effect).
  // Only a clamped paragraph can be measured, since open it never overflows.
  const bodyRef = useCallback((el: HTMLParagraphElement | null) => {
    if (!el) return
    const clamped = () => getComputedStyle(el).overflowY === "hidden"
    const overflow = () => el.scrollHeight > el.clientHeight + 1
    if (clamped()) setOverflows(overflow())
    // Wrapping changes with the panel's width, and with a late font swap.
    const observer = new ResizeObserver(() => {
      if (clamped()) setOverflows(overflow())
    })
    observer.observe(el)
    document.fonts?.ready.then(() => {
      if (el.isConnected && clamped()) setOverflows(overflow())
    })
    return () => observer.disconnect()
  }, [])

  // The title is the link, so it reads as "this review on the App Store";
  // a review without a title makes its date the link. Its name says which
  // review, since a list of five otherwise reads five identical links.
  const day = formatDay(review.post_created_at)
  const which = title ? `\u201c${title}\u201d` : `the review from ${day}`
  const linkProps = {
    href: appReviewsUrl(appId, review.country),
    label: `Read ${which} on the App Store, opens in a new tab`,
    tooltip: "Read on the App Store",
  }

  return (
    <li className="flex flex-col gap-1">
      {/* The stars on the left, the date on the right edge (Attio's email
          list). An untitled review's date is its link, and its arrow hangs
          into the panel's margin so the dates keep one right edge. */}
      <div className="flex items-center gap-3">
        <StarRating rating={review.star_rating} />
        {title ? (
          <span className={cn(typeClass("caption"), "ml-auto shrink-0 tabular-nums text-muted-foreground")}>{day}</span>
        ) : (
          <ExternalTextLink {...linkProps} overlay className={cn(typeClass("caption"), "ml-auto shrink-0 tabular-nums text-muted-foreground")}>
            {day}
          </ExternalTextLink>
        )}
      </div>
      {title && (
        <p className={cn(typeClass("body"), "min-w-0 break-words")} style={{ fontVariationSettings: fontWeights.semibold }}>
          <ExternalTextLink {...linkProps}>{title}</ExternalTextLink>
        </p>
      )}
      <div className="relative">
        <p
          // A new paragraph per language, so it's measured again.
          key={String(asWritten)}
          ref={bodyRef}
          id={bodyId}
          // Clamped, the paragraphs run together (as the App Store's preview
          // does): a blank line between them would otherwise land on the
          // third line, leaving "… more" beside an empty line.
          className={cn(typeClass("body"), "break-words", open ? "whitespace-pre-line" : "line-clamp-3")}
        >
          {start > 0 && "\u2026 "}
          {named ? highlight(body.slice(start), [named]).segments.map((s, i) => s.mark
            ? <span key={i} style={{ fontVariationSettings: fontWeights.semibold }}>{s.text}</span> : s.text) : body}
        </p>
        {(overflows || start > 0) && !open && (
          // The App Store's "… more": over the end of the clamp's last line,
          // on the panel's own surface with a short fade in front of it.
          <button
            ref={takeFocus}
            type="button"
            onClick={toggle}
            aria-expanded={false}
            aria-controls={bodyId}
            className={cn(toggleClass, "absolute right-0 bottom-0 pl-6")}
            style={{ background: `linear-gradient(to right, transparent, var(--surface-${surface}) 1.25rem)` }}
          >
            <span aria-hidden>{"\u2026 "}</span>more
            <span className="sr-only"> of this review</span>
          </button>
        )}
      </div>
      {open && (
        <button
          ref={takeFocus}
          type="button"
          onClick={toggle}
          aria-expanded
          aria-controls={bodyId}
          className={cn(toggleClass, "self-start")}
        >
          less
          <span className="sr-only"> of this review</span>
        </button>
      )}
      {review.original && (
        <button type="button" onClick={() => setAsWritten(o => !o)} className={cn(toggleClass, "self-start")}>
          {asWritten ? "Show translation" : "Show original"}
          <span className="sr-only"> of this review</span>
        </button>
      )}
    </li>
  )
}

/** App Store reviews in the finding and chart panels, newest first, separated by spacing only
 *  (16px, the panel's gap between a section's items): never a line between
 *  two reviews. A review's `named` is the app it's shown for naming. */
export function ReviewList({ reviews, appId }: { reviews: Array<SourceReview & { named?: string | null }>; appId: string }) {
  return (
    <ul className="flex flex-col gap-4">
      {reviews.map(review => (
        <PanelReview key={review.source_id} review={review} appId={appId} named={review.named} />
      ))}
    </ul>
  )
}

/** Evidence quotes that aren't word for word in any review, so none silently
 *  disappears: a muted line, then each quote as body text. */
export function UnmatchedQuotes({ quotes, title = "Not found word for word in the reviews" }: { quotes: string[]; title?: string }) {
  if (!quotes.length) return null
  return (
    <div className="flex flex-col gap-2">
      <p className={cn(typeClass("body"), "text-muted-foreground")}>{title}</p>
      <ul className="flex flex-col gap-2">
        {quotes.map((quote, i) => (
          <li key={i} className={cn(typeClass("body"), "break-words")}>&ldquo;{quote}&rdquo;</li>
        ))}
      </ul>
    </div>
  )
}
