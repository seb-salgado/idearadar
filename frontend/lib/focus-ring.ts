/** The one keyboard focus mark, as Fluid's Button draws it: a 1px ring in the
 *  accent. For anything clickable that isn't a Fluid component. */
export const focusRing =
  "outline-none focus-visible:ring-1 focus-visible:ring-[color:var(--focus-ring,#6B97FF)]"

/** The same ring drawn inside the edge, for full-width rows and anything in a
 *  box that would clip it. */
export const focusRingInset = `${focusRing} focus-visible:ring-inset`

/** The same ring drawn round a part of the focused thing (its `group`), for a
 *  mark too small to carry one: a chart block's ring goes round its name. */
export const focusRingGroup =
  "after:pointer-events-none after:absolute group-focus-visible:after:ring-1 group-focus-visible:after:ring-[color:var(--focus-ring,#6B97FF)]"
