"use client"

import { useRef, useState } from "react"
import { IconPlus, IconX } from "@tabler/icons-react"
import { Field } from "@/components/form-field"
import { PlusButton } from "@/components/plus-button"
import { Button } from "@/components/ui/button"
import { DropdownContent, DropdownMenu, DropdownSearch, DropdownTrigger } from "@/components/ui/dropdown"
import { MenuItem } from "@/components/ui/menu-item"
import { Tooltip } from "@/components/ui/tooltip"
import { countryName, findCountries, inOrder, MAX_COUNTRIES } from "@/lib/countries"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** Decorative: the country's name is always beside it. */
function Flag({ code }: { code: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- a small local SVG, nothing to optimize
    <img src={`/flags/${code}.svg`} alt="" width={18} height={12} className="h-3 w-[18px] shrink-0 rounded-[2px] outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10" />
  )
}

/** A country as the chip an app is, with its flag for the icon. */
function CountryChip({ code, disabled, onRemove }: { code: string; disabled?: boolean; onRemove?: () => void }) {
  return (
    <div className={cn("flex h-7 max-w-full items-center gap-1.5 rounded-lg bg-hover pl-2", onRemove ? "pr-1" : "pr-2.5")}>
      <Flag code={code} />
      <span className={cn(typeClass("caption"), "min-w-0 truncate text-foreground")}>{countryName(code)}</span>
      {onRemove && (
        <Button
          variant="ghost" size="icon-compact" aria-label={`Remove ${countryName(code)}`} disabled={disabled} onClick={onRemove}
          className="size-5 shrink-0 after:absolute after:-inset-1"
        >
          <IconX strokeWidth={1.75} />
        </Button>
      )}
    </div>
  )
}

/** The App Store countries, only to read. */
export function CountryChips({ countries }: { countries: string[] }) {
  return (
    <ul className="flex flex-wrap gap-1.5">
      {countries.map(code => <li key={code} className="min-w-0"><CountryChip code={code} /></li>)}
    </ul>
  )
}

/** The place a button has in a list right now, kept as the list grows. It still
 *  scrolls along with the list. */
function placeIn(list: Element, button: Element) {
  const [from, at] = [list.getBoundingClientRect(), button.getBoundingClientRect()]
  return {
    contextElement: list,
    getBoundingClientRect: () => {
      const now = list.getBoundingClientRect()
      return new DOMRect(now.x + at.x - from.x, now.y + at.y - from.y, at.width, at.height)
    },
  }
}

/** The App Store countries as chips, and the button that adds to them. Each one
 *  shows as it's ticked. The menu stays open to pick several, which are handed
 *  over together when it closes, so they're saved once. One always stays.
 *
 *  `add` is where the button goes: at the end of the chips with its words
 *  (`labelled`) or as a grey plus (`chip`), or, with `title`, as a plain plus
 *  beside the field's name, the way the settings have it for apps. */
export function CountryField({ countries, disabled = false, add = "labelled", title, onChange }: {
  countries: string[]
  disabled?: boolean
  onChange: (countries: string[]) => void
} & ({ add?: "labelled" | "chip"; title?: undefined } | { add: "title"; title: string })) {
  /** What's ticked while the menu is open. */
  const [draft, setDraft] = useState<string[] | null>(null)
  const [query, setQuery] = useState("")
  const list = useRef<HTMLUListElement>(null)
  const adder = useRef<HTMLLIElement>(null)
  /** Where the button was when the menu opened. The new chips push it along, and
   *  the menu would jump away from the pointer with it. */
  const [place, setPlace] = useState<ReturnType<typeof placeIn>>()
  const shown = findCountries(query)
  const picked = draft ?? countries
  const open = draft !== null

  function toggle(code: string) {
    const next = picked.includes(code) ? picked.filter(c => c !== code) : inOrder([...picked, code])
    if (next.length && next.length <= MAX_COUNTRIES) setDraft(next)
  }
  function openChange(open: boolean) {
    if (open) {
      setDraft(countries)
      if (list.current && adder.current) setPlace(placeIn(list.current, adder.current))
      return
    }
    setQuery("")
    setDraft(null)
    if (draft && (draft.length !== countries.length || draft.some(c => !countries.includes(c)))) onChange(draft)
  }
  const menu = (
    <DropdownMenu open={open} onOpenChange={openChange} disabled={disabled}>
      {add === "labelled" ? (
        <DropdownTrigger render={<Button variant="secondary" size="compact" leadingIcon={IconPlus} disabled={disabled}>Add country</Button>} />
      ) : (
        <Tooltip content="Add country" hoverable={false} side={add === "chip" ? "top" : "left"} forceOpen={open ? false : undefined}>
          <DropdownTrigger render={<PlusButton label="Add country" chip={add === "chip"} active={open} disabled={disabled} />} />
        </Tooltip>
      )}
      {/* Under its button, like Add app's. */}
      <DropdownContent
        anchor={place} align={add === "title" ? "end" : "start"}
        className="w-64" checkedIndices={shown.flatMap(([code], i) => picked.includes(code) ? [i] : [])}
      >
        <DropdownSearch value={query} onValueChange={setQuery} placeholder="Country" aria-label="Find a country by name" />
        {shown.length > 0 ? shown.map(([code, name], i) => (
          <MenuItem
            key={code} index={i} label={name} leading={<Flag code={code} />} checked={picked.includes(code)}
            closeOnClick={false} disabled={!picked.includes(code) && picked.length >= MAX_COUNTRIES} onSelect={() => toggle(code)}
          />
        )) : <p role="status" className={cn(typeClass("body"), "px-3 py-2 text-muted-foreground")}>No country found</p>}
      </DropdownContent>
    </DropdownMenu>
  )
  const chips = (
    <ul ref={list} className="flex flex-wrap gap-1.5">
      {picked.map(code => (
        <li key={code} className="min-w-0">
          <CountryChip code={code} disabled={disabled} onRemove={picked.length > 1 ? () => onChange(picked.filter(c => c !== code)) : undefined} />
        </li>
      ))}
      {add !== "title" && <li ref={adder}>{menu}</li>}
    </ul>
  )
  return title === undefined ? chips : <Field label={title} action={menu}>{chips}</Field>
}
