import type { ComponentProps } from "react"
import { IconPlus } from "@tabler/icons-react"
import { Button } from "@/components/ui/button"

/** The plus that adds to a list: only the glyph, grey on hover and while its
 *  menu is open, so it never outweighs what's in the list.
 *  Beside the list's title the glyph sits on the column's edge and the button
 *  hangs outside it. As a `chip` it ends a row of chips, as high as they are. */
export function PlusButton({ label, chip = false, ...props }: Omit<ComponentProps<typeof Button>, "children" | "variant" | "size"> & {
  label: string
  chip?: boolean
}) {
  return (
    <Button variant="ghost" size="icon-compact" aria-label={label} className={chip ? undefined : "-mr-2.5"} {...props}>
      <IconPlus strokeWidth={1.75} />
    </Button>
  )
}
