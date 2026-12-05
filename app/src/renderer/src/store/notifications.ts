// In-app notifications: a toast stack (bottom-right) and one detail dialog at a time.
import { create } from 'zustand'

export interface Toast {
  id: number
  kind: 'error' | 'info'
  /** Plain-language text shown to the user. */
  text: string
  /** Stable error code (errors.<code>) when it is an error. */
  code?: string
  /** Where it happened, e.g. "composition.subtitles" or "task:analysis". */
  context: string
  /** Technical details for the dialog (engine message, stack). */
  detail?: string
  at: number
}

/** The same message from the same place within this window is shown once. */
const DEDUPE_MS = 5000
const MAX_TOASTS = 4
export const TOAST_TTL_MS = 10_000

interface NotificationStore {
  toasts: Toast[]
  /** Toast whose details are open. */
  details: Toast | null
  push(toast: Omit<Toast, 'id' | 'at'>): Toast | null
  dismiss(id: number): void
  openDetails(toast: Toast | null): void
}

let nextId = 1

export const useNotifications = create<NotificationStore>((set, get) => ({
  toasts: [],
  details: null,
  push: (toast) => {
    const now = Date.now()
    const dup = get().toasts.find((t) => t.context === toast.context && t.text === toast.text && now - t.at < DEDUPE_MS)
    if (dup) return null
    const full: Toast = { ...toast, id: nextId++, at: now }
    set((s) => ({ toasts: [...s.toasts, full].slice(-MAX_TOASTS) }))
    return full
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  openDetails: (toast) => set({ details: toast }),
}))
