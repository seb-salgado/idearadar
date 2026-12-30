import { createContext } from "react"

/** The chat a button is in (components/chat-scope.tsx). Outside one there is
 *  no chat, and so no message box to go to. */
export interface ChatContextValue {
  /** The open chat's id, asked at the time. Null once it's closed. */
  open: () => number | string | null
  /** A reply or an approval is on its way, which can change every card. */
  blocked: boolean
}

export const ChatContext = createContext<ChatContextValue>({ open: () => null, blocked: false })
