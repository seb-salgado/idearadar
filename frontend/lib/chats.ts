import { useEffect, useMemo, useState, useSyncExternalStore } from "react"
import * as api from "@/lib/api"
import { createChatStore } from "@/lib/chat-store"
import { useVisible } from "@/lib/runs"
import type { ChatRecord, Limits, PlanEdit } from "@/lib/types"

export interface Chats {
  /** The one last written in first. Null until they're loaded. */
  chats: ChatRecord[] | null
  refresh: () => Promise<void>
  /** Write in a chat, or in a new one (null). Returns the chat's id. */
  send: (id: number | null, text: string) => Promise<number>
  /** Approve a card or use a choice, at the price it shows (null without one). */
  act: (id: number, actionId: string, price: number | null, limits?: Limits) => Promise<unknown>
  saveCard: (id: number, cardId: string, change: PlanEdit) => Promise<unknown>
  markSeen: (id: number) => void
  remove: (id: number) => Promise<void>
}

/** Saved chats (lib/chat-store.ts). */
export function useChats(): Chats {
  const [store] = useState(() => createChatStore({
    chats: api.fetchChats, chat: api.fetchChat, remove: api.deleteChat, seen: api.markChatSeen,
  }))
  const chats = useSyncExternalStore(store.subscribe, store.get, store.get)
  const visible = useVisible()
  useEffect(() => { store.refresh() }, [store])
  useEffect(() => {
    store.setVisible(visible)
    return () => store.setVisible(false)
  }, [store, visible])
  return useMemo(() => ({
    chats, refresh: store.refresh, markSeen: store.markSeen, remove: store.remove,
    send: async (id, text) => (await store.write(id, () => api.writeInChat(id, text))).id,
    act: (id, actionId, price, limits) => store.write(id, () => api.doInChat(id, actionId, {
      ...(price !== null && { price_usd: price }), ...(limits && { limits }),
    })),
    saveCard: (id, cardId, change) => store.write(id, () => api.saveCard(id, cardId, change)),
  }), [chats, store])
}
