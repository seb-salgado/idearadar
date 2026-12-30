import { createContext } from "react"

/** What a refusal that names a run in the way needs: whether that run has
 *  ended since, and to have it read if it isn't known yet. */
export const RunsOver = createContext<{ isOver: (id: string) => boolean; need: (ids: string[]) => void }>({
  isOver: () => false, need: () => {},
})
