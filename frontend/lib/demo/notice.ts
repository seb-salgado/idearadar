/** Whether the demo's notice is up, and which press brought it. */
let shown = 0
const listeners = new Set<() => void>()
const tell = (next: number) => { shown = next; listeners.forEach(l => l()) }

let presses = 0
export const showDemoNotice = () => tell(++presses)
export const hideDemoNotice = () => tell(0)
export const demoNotice = {
  get: () => shown,
  subscribe(listener: () => void) {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  },
}
