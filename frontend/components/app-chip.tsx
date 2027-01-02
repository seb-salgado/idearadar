import { IconX } from "@tabler/icons-react"
import { AppIcon } from "@/components/app-icon"
import { Button } from "@/components/ui/button"
import { shortAppName } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/**
 * An app as a grey chip: its icon and its name without the tagline. A chip is
 * something to act on. An app that's only named is NamedApp (found-in.tsx).
 *
 * It only draws: ⌘K's options take the click themselves, and light the chip
 * with `active`.
 * With `onRemove` it's a pick that can be taken back, by the button at its end.
 */
export function AppChip({
  appId, appName, active = false, onRemove, disabled,
}: {
  appId: string
  appName: string
  active?: boolean
  onRemove?: () => void
  /** It can't be removed now. */
  disabled?: boolean
}) {
  const className = cn(
    "flex h-7 max-w-full items-center gap-1.5 rounded-lg pl-1 pr-2.5",
    // See-through, so it shows on the page, a panel and a dialog alike.
    active ? "bg-active" : "bg-hover",
  )
  const content = (
    <>
      <AppIcon appId={appId} appName={appName} decorative className="size-5" />
      <span className={cn(typeClass("caption"), "min-w-0 truncate text-foreground")}>{shortAppName(appName)}</span>
    </>
  )
  if (onRemove) {
    return (
      <div className={cn(className, "pr-1")}>
        {content}
        <Button
          variant="ghost" size="icon-compact" aria-label={`Remove ${shortAppName(appName)}`} disabled={disabled} onClick={onRemove}
          // As high as the chip to press, though it's drawn smaller.
          className="size-5 shrink-0 after:absolute after:-inset-1"
        >
          <IconX strokeWidth={1.75} />
        </Button>
      </div>
    )
  }
  return <div className={className}>{content}</div>
}
