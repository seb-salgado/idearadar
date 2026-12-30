import { Badge } from "@/components/ui/badge"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** The name of a section, the same in both side panels and the Insights and
 *  Activity tabs: body size, regular, muted, with a count Badge after the
 *  label when there's something to count. It's a fixed label, so it stays
 *  quieter than the content under it (chat 2026-12-18). */
export function SectionTitle({
  children, count, as: Tag = "h3",
}: {
  children: string
  count?: number
  as?: "h3" | "h4" | "h5"
}) {
  return (
    <Tag className={cn(typeClass("body"), "flex items-center gap-2 text-muted-foreground")}>
      {children}
      {!!count && <Badge variant="count" size="compact">{count}</Badge>}
    </Tag>
  )
}
