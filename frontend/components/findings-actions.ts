import { IconDownload, IconMail, IconMailOpened } from "@tabler/icons-react"
import { downloadMarkdown } from "@/components/export-menu"
import type { CommandMenuItemData } from "@/components/ui/command-menu"
import { batchFilename, exportFilename, findingMarkdown, findingsMarkdown } from "@/lib/finding-export"
import type { Finding } from "@/lib/types"

/** The selection bar's actions. The table hands over what is ticked in its own
 *  order, so a download reads top to bottom like the table. `from` names where
 *  they come from, in the download. */
export function findingsActions(
  items: Finding[], from: string, markRows: (ids: number[], seen: boolean) => void,
): CommandMenuItemData[] {
  // One action that flips: anything new in the selection can be marked
  // opened; with nothing new, it can be marked new again.
  const anyNew = items.some(r => r.is_new)
  const ctx = () => ({ loopName: from, exportedAt: new Date() })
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
        ? downloadMarkdown(findingMarkdown(items[0], ctx()), exportFilename(items[0].name))
        : downloadMarkdown(findingsMarkdown(items, ctx()), batchFilename(from, items.length, "findings")),
    },
  ]
}
