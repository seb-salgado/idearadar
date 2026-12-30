"use client"

import { useEffect, useSyncExternalStore } from "react"
import { createIconStore } from "@/lib/icon-store"

// Maps an App Store app_id → its icon URL: saved ones seeded from the API,
// the rest resolved from Apple's public iTunes lookup. One store for the
// whole session, so each app is only looked up once.
const store = createIconStore(url => fetch(url))

// Pre-populate the store with known icon URLs (e.g. from the apps status API)
// so useAppIcons skips the iTunes call for those ids. A null/empty seed is
// ignored, so it never clobbers a resolved URL and the lookup can still run.
// It redraws icons right away, so call it from effects or callbacks, never
// during render.
export function seedIconCache(seeds: Record<string, string | null>) {
  store.seed(seeds)
}

// Returns a map of app_id → icon URL (or null while loading / on miss).
// Re-renders whenever any icon arrives, whoever asked for it.
export function useAppIcons(appIds: string[]): Map<string, string | null> {
  const key = appIds.slice().sort().join(",")
  useSyncExternalStore(store.subscribe, store.version, store.version)

  useEffect(() => {
    store.request(key ? key.split(",") : [])
  }, [key])

  return new Map(appIds.map(id => [id, store.get(id)]))
}
