"use client"

import { useEffect, useRef, useState } from "react"
import { IconCheck, IconChevronDown, IconCopy, IconDownload, IconShare2 } from "@tabler/icons-react"
import { Button } from "@/components/ui/button"
import { Tooltip } from "@/components/ui/tooltip"
import { MenuItem } from "@/components/ui/menu-item"
import { DropdownMenu, DropdownTrigger, DropdownContent } from "@/components/ui/dropdown"
import { markdownToHtml } from "@/lib/markdown-html"

/** What the panel exports: built only when picked, so the open panel doesn't
 *  rebuild a document nobody asked for on every render. */
export interface ExportDoc {
  markdown: () => string
  filename: string
}

/** How long the button says "Copied" after a copy. */
const COPIED_MS = 1600

/** Puts the document on the clipboard twice: as HTML, so Google Docs, Notion,
 *  Slack and email paste it formatted, and as Markdown, which a plain text
 *  field takes. The async clipboard can be refused (an embedded browser, a
 *  window without focus), and the older copy command still works there, so it
 *  is the fallback. Whether either worked. */
async function writeClipboard(markdown: string): Promise<boolean> {
  const html = markdownToHtml(markdown)
  try {
    await navigator.clipboard.write([new ClipboardItem({
      "text/html": new Blob([html], { type: "text/html" }),
      "text/plain": new Blob([markdown], { type: "text/plain" }),
    })])
    return true
  } catch {
    const focused = document.activeElement as HTMLElement | null
    // The command copies the selection, so there has to be one; `onCopy` then
    // replaces it with both forms.
    const area = document.createElement("textarea")
    area.value = markdown
    area.setAttribute("readonly", "")
    area.style.position = "fixed"
    area.style.opacity = "0"
    const onCopy = (e: ClipboardEvent) => {
      if (!e.clipboardData) return
      e.clipboardData.setData("text/html", html)
      e.clipboardData.setData("text/plain", markdown)
      e.preventDefault()
    }
    document.body.appendChild(area)
    area.addEventListener("copy", onCopy)
    area.select()
    const ok = document.execCommand("copy")
    area.remove()
    focused?.focus()
    return ok
  }
}

/** Saves Markdown as a file, here and from the table's batch bar. */
export function downloadMarkdown(markdown: string, filename: string) {
  const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown;charset=utf-8" }))
  const a = document.createElement("a")
  a.href = url
  a.download = filename
  a.click()
  // Not at once: Safari can drop a download whose URL is revoked in the
  // same task as the click.
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/**
 * The panel header's Export menu (spec: chat 2026-10-26). Copy is first
 * because pasting into Notion, Linear or Slack is the usual next step, and
 * needs no format in its name: the app pasted into picks one. The download is
 * for attaching a file. The menu closes on pick, so the button
 * itself says "Copied" for a moment as the only confirmation.
 */
export function ExportMenu({
  doc, variant = "ghost", iconOnly = false, align = "end",
}: {
  doc: ExportDoc
  /** Ghost by default; the finding panel passes secondary, its main action. */
  variant?: "secondary" | "tertiary" | "ghost"
  /** Just the export glyph, named by a tooltip that stays shut while the
   *  menu is open. */
  iconOnly?: boolean
  align?: "start" | "end"
}) {
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])

  async function copy() {
    if (!(await writeClipboard(doc.markdown()))) return
    setCopied(true)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setCopied(false), COPIED_MS)
  }

  const trigger = iconOnly ? (
    <DropdownTrigger
      render={
        <Button variant={variant} size="icon-compact" active={open} aria-label={copied ? "Copied" : "Export"}>
          {copied ? <IconCheck strokeWidth={1.75} /> : <IconShare2 strokeWidth={1.75} />}
        </Button>
      }
    />
  ) : (
    <DropdownTrigger
      render={
        <Button
          variant={variant}
          size="compact"
          active={open}
          leadingIcon={copied ? IconCheck : undefined}
          trailingIcon={copied ? undefined : IconChevronDown}
        >
          {copied ? "Copied" : "Export"}
        </Button>
      }
    />
  )

  return (
    <DropdownMenu open={open} onOpenChange={setOpen} size="compact">
      {iconOnly ? (
        <Tooltip content={copied ? "Copied" : "Export"} side="bottom" forceOpen={open ? false : undefined}>
          {trigger}
        </Tooltip>
      ) : trigger}
      <DropdownContent align={align} className="w-48">
        <MenuItem index={0} icon={IconCopy} label="Copy" onSelect={copy} />
        <MenuItem index={1} icon={IconDownload} label="Download as Markdown" onSelect={() => downloadMarkdown(doc.markdown(), doc.filename)} />
      </DropdownContent>
    </DropdownMenu>
  )
}
