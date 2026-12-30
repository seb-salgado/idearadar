import type { ReactNode } from "react"
import { Select, SelectContent, SelectItem, SelectTrigger } from "@/components/ui/select"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** A label over its field, the way Fluid's own InputField has it. `action` is a
 *  button at the end of the label's line. */
export function Field({ label, action, children }: { label: string; action?: ReactNode; children: ReactNode }) {
  const name = <span aria-hidden className={cn(typeClass("body"), "text-muted-foreground")}>{label}</span>
  return (
    <div role="group" aria-label={label} className="flex min-w-0 flex-col gap-1">
      {action ? <div className="flex min-h-7 items-center justify-between gap-2">{name}{action}</div> : name}
      {children}
    </div>
  )
}

/** Fluid's Select over a list of values, as wide as its field. */
export function Choose<T extends string | number | null>({ name, value, options, label, disabled, onChange }: {
  name: string
  value: T
  options: T[]
  label: (value: T) => string
  disabled?: boolean
  onChange: (value: T) => void
}) {
  return (
    <Select value={String(value)} onValueChange={v => onChange(options.find(o => String(o) === v)!)} disabled={disabled}>
      <SelectTrigger aria-label={name} className="w-full min-w-0" />
      <SelectContent>
        {options.map((o, i) => <SelectItem key={String(o)} index={i} value={String(o)}>{label(o)}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}
