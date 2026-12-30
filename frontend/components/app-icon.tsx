"use client"

import { useAppIcons } from "@/lib/app-icons"
import { cn } from "@/lib/utils"
import { fontWeights } from "@/lib/font-weight"

// Deterministic pastel background from the app name, used for the fallback tile.
const PALETTE = [
  "bg-rose-500", "bg-orange-500", "bg-amber-500", "bg-emerald-500",
  "bg-teal-500", "bg-sky-500", "bg-indigo-500", "bg-violet-500", "bg-fuchsia-500",
]

function colorFor(name: string): string {
  let hash = 0
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) | 0
  return PALETTE[Math.abs(hash) % PALETTE.length]
}

export function AppIcon({
  appId,
  appName,
  className,
  decorative = false,
}: {
  appId: string
  appName: string
  className?: string
  /** The app's name is already next to the icon, so hide the icon from screen readers. */
  decorative?: boolean
}) {
  const icons = useAppIcons([appId])
  const url = icons.get(appId)
  const box = cn("rounded-[22%] shrink-0 overflow-hidden", className)

  if (url) {
    // Plain <img> (not next/image) to avoid remote-domain config for Apple's CDN.
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={url} alt={decorative ? "" : `${appName} icon`} className={cn(box, "object-cover")} />
  }

  return (
    <div
      aria-hidden={decorative || undefined}
      className={cn(box, colorFor(appName), "flex items-center justify-center")}
    >
      <span className="text-white leading-none" style={{ fontSize: "45%", fontVariationSettings: fontWeights.semibold }}>
        {appName.charAt(0).toUpperCase()}
      </span>
    </div>
  )
}
