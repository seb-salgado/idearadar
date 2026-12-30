/**
 * The exports' Markdown as HTML, for the clipboard's formatted half. Reads
 * only what finding-export.ts writes, not Markdown at large: headings, lists,
 * quotes, a rule, bold, italic and links.
 *
 * Reviews are strangers' text, so every character that comes from the document
 * is escaped, and the tags here are the only ones that can come out. A link
 * must be https.
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/).
 */

const ENTITIES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }

function escapeHtml(text: string): string {
  return text.replace(/[&<>"]/g, c => ENTITIES[c])
}

/** In order: an escaped character, a link, bold or italic with escapes kept
 *  whole inside, a run of plain text, then any character left over. */
const INLINE =
  /\\([!-/:-@[-`{-~])|\[((?:\\.|[^\]\\])*)\]\((https:\/\/[^\s()]+)\)|\*\*((?:\\.|[^*\\])+)\*\*|_((?:\\.|[^_\\])+)_|[^\\[*_]+|[\s\S]/g

function inline(text: string): string {
  return text.replace(INLINE, (all, escaped?: string, label?: string, url?: string, bold?: string, italic?: string) => {
    if (escaped) return escapeHtml(escaped)
    if (url) return `<a href="${escapeHtml(url)}">${inline(label ?? "")}</a>`
    if (bold) return `<strong>${inline(bold)}</strong>`
    if (italic) return `<em>${inline(italic)}</em>`
    return escapeHtml(all)
  })
}

/** Lines of one paragraph, each kept on its own line. */
function paragraph(lines: string[]): string {
  return `<p>${lines.map(inline).join("<br>")}</p>`
}

/** Splits lines into paragraphs at the empty ones. */
function paragraphs(lines: string[]): string {
  return lines.join("\n").split(/\n{2,}/).filter(Boolean).map(p => paragraph(p.split("\n"))).join("")
}

function list(tag: "ul" | "ol", lines: string[], marker: RegExp): string {
  const items: string[][] = []
  for (const line of lines) {
    if (marker.test(line) || !items.length) items.push([line.replace(marker, "")])
    else items[items.length - 1].push(line)
  }
  return `<${tag}>${items.map(item => `<li>${item.map(inline).join("<br>")}</li>`).join("")}</${tag}>`
}

function block(text: string): string {
  if (text === "---") return "<hr>"
  const heading = text.match(/^(#{1,6}) (.*)$/)
  if (heading) return `<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`
  const lines = text.split("\n")
  if (lines.every(line => line.startsWith(">"))) {
    return `<blockquote>${paragraphs(lines.map(line => line.replace(/^> ?/, "")))}</blockquote>`
  }
  if (lines[0].startsWith("- ")) return list("ul", lines, /^- /)
  if (/^\d+\. /.test(lines[0])) return list("ol", lines, /^\d+\. /)
  return paragraph(lines)
}

export function markdownToHtml(markdown: string): string {
  return markdown.split(/\n{2,}/).map(part => part.replace(/^\n+|\n+$/g, "")).filter(Boolean).map(block).join("\n")
}
