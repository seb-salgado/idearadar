/**
 * Where the cursor goes once the server has answered a button. Null leaves it
 * where it is. No imports, so it also runs under plain `node` (tests/).
 */
export function focusAfter<E extends { isConnected: boolean }>({ sameChat, worked, toComposer, from, now, body, composer }: {
  /** The chat it was asked in is still the one that's open. */
  sameChat: boolean
  worked: boolean
  /** The button is gone once it worked, so the message box is next. */
  toComposer: boolean
  /** What had it when the button was pressed, and what has it now. */
  from: E | null
  now: E | null
  body: E
  composer: E | null
}): E | null {
  if (!sameChat) return null
  if (now && now !== from && now !== body) return null
  const next = toComposer ? composer : null
  if (worked) return next
  return from?.isConnected && from !== body ? from : next
}
