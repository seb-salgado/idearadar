import { useRef, useState, type CSSProperties } from "react"
import { AppIcon } from "@/components/app-icon"
import { Badge } from "@/components/ui/badge"
import { Tooltip } from "@/components/ui/tooltip"
import { APP_ICONS } from "@/lib/people"
import { shortAppName } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

interface App { app_id: string; app_name: string }

const names = (apps: App[]) => apps.map(a => shortAppName(a.app_name)).join(", ")

/** Apps as icons, up to APP_ICONS, then "+N". Each says its name on hover, the
 *  "+N" the names of the rest. Only a picture: a click on it opens the
 *  finding, like anywhere else on its row. */
export function FoundInIcons({ apps }: { apps: App[] }) {
  const rest = apps.slice(APP_ICONS)
  return (
    // A block flex, not inline: on the text's baseline the icons added a
    // descender's worth under them and made these rows 6px taller.
    <div className="flex w-fit shrink-0 items-center gap-1">
      <span className="sr-only">{names(apps)}</span>
      {apps.slice(0, APP_ICONS).map(a => (
        <Tooltip key={a.app_id} content={shortAppName(a.app_name)} hoverable={false}>
          <span aria-hidden className="block"><AppIcon appId={a.app_id} appName={a.app_name} className="size-5" decorative /></span>
        </Tooltip>
      ))}
      {rest.length > 0 && (
        <Tooltip content={names(rest)} hoverable={false}>
          <span aria-hidden className="flex"><Badge variant="count" size="compact">+{rest.length}</Badge></span>
        </Tooltip>
      )}
    </div>
  )
}

/** The Findings table's cell: an app is its icon and name, as in the side
 *  panel, so there's no icon to recognize. Two of them, the one with most
 *  reviews first, then "+N". A name that doesn't fit ends in "…". An icon sits closer
 *  to its own name than to the next app. */
export function FoundInCell({ apps }: { apps: App[] }) {
  const [first, second, ...rest] = apps
  if (!second) return <NamedApp app={first} className="w-full" />
  // What the first leaves for the rest: the second's gap and icon, as much of its
  // name as can be read (all of a short one), and the "+N".
  const room = `calc(${rest.length ? 5 : 2.5}rem + min(3.5rem, ${shortAppName(second.app_name).length * 0.6}rem))`
  return (
    <div className="@container w-full min-w-0">
      {/* Too narrow for two names: one app, and the others counted. Narrower
          still, its name would be a letter or two, so the icon stands alone. */}
      <div className="flex min-w-0 items-center gap-3 @min-[14rem]:hidden">
        <NamedApp app={first} className="min-w-0" nameClass="hidden @min-[7rem]:block" />
        <More apps={apps.slice(1)} />
      </div>
      <div className="hidden min-w-0 items-center gap-3 @min-[14rem]:flex">
        <NamedApp app={first} className="shrink-0" style={{ maxWidth: `calc(100% - ${room})` }} />
        <NamedApp app={second} className="min-w-0" />
        <More apps={rest} />
      </div>
    </div>
  )
}

/** An app's icon and name. Cut short or hidden, the whole name is on hover;
 *  in full, a tip would only repeat it. */
export function NamedApp({ app, className, style, nameClass }: { app: App; className?: string; style?: CSSProperties; nameClass?: string }) {
  const name = shortAppName(app.app_name)
  const text = useRef<HTMLSpanElement>(null)
  const [cut, setCut] = useState(false)
  return (
    <Tooltip content={name} hoverable={false} forceOpen={cut ? undefined : false}>
      <span
        className={cn("flex items-center gap-1.5", className)}
        style={style}
        // Read as the pointer arrives, before the tip's delay is up.
        onPointerEnter={() => {
          const el = text.current
          setCut(!!el && (el.offsetWidth === 0 || el.scrollWidth > el.clientWidth))
        }}
      >
        <AppIcon appId={app.app_id} appName={app.app_name} className="size-5" decorative />
        <span ref={text} className={cn(typeClass("body"), "truncate text-muted-foreground", nameClass)}>{name}</span>
      </span>
    </Tooltip>
  )
}

function More({ apps }: { apps: App[] }) {
  if (!apps.length) return null
  return (
    <span className="flex shrink-0">
      <span className="sr-only">{names(apps)}</span>
      <Tooltip content={names(apps)} hoverable={false}>
        <span aria-hidden className="flex"><Badge variant="count" size="compact">+{apps.length}</Badge></span>
      </Tooltip>
    </span>
  )
}
