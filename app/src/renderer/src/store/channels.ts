// Channel watcher screen: favourite channels, their last check and what it queued.
import { create } from 'zustand'
import type { WatchedChannel, WatchedChannelPatch, WatchView } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { notifyError } from '../lib/notify'
import { useEngineStore } from './engine'
import { useProjectStore } from './project'

interface ChannelsStore {
  view: WatchView | null
  loading: boolean
  /** add-channel request in flight */
  adding: boolean
  addError: UiError | null
  /** channel ids being checked right now */
  checking: string[]
  load(): Promise<void>
  add(url: string, importLatest: number): Promise<boolean>
  patch(id: string, patch: Partial<WatchedChannelPatch>): Promise<void>
  remove(id: string): Promise<void>
  check(id: string): Promise<void>
  checkAll(): Promise<void>
}

const client = () => useEngineStore.getState().client

function replaceChannel(view: WatchView | null, ch: WatchedChannel): WatchView | null {
  return view && { ...view, channels: view.channels.map((c) => (c.id === ch.id ? ch : c)) }
}

export const useChannelsStore = create<ChannelsStore>((set, get) => ({
  view: null,
  loading: false,
  adding: false,
  addError: null,
  checking: [],

  load: async () => {
    const c = client()
    if (!c) return
    set({ loading: true })
    try {
      set({ view: await c.listWatchedChannels() })
    } catch (err) {
      notifyError(err, 'channels.load', { once: 'channels.load' })
    } finally {
      set({ loading: false })
    }
  },

  add: async (url, importLatest) => {
    const c = client()
    if (!c || get().adding) return false
    set({ adding: true, addError: null })
    try {
      const res = await c.addWatchedChannel({ url: url.trim(), import_latest: importLatest })
      for (const item of res.items ?? []) if (item.task) useEngineStore.getState().addTask(item.task)
      await get().load()
      if (res.items?.length) void useProjectStore.getState().loadRecent()
      return true
    } catch (err) {
      set({ addError: toUiError(err) })
      return false
    } finally {
      set({ adding: false })
    }
  },

  patch: async (id, patch) => {
    const c = client()
    if (!c) return
    try {
      const ch = await c.patchWatchedChannel(id, patch)
      set((s) => ({ view: replaceChannel(s.view, ch) }))
    } catch (err) {
      notifyError(err, 'channels.patch')
    }
  },

  remove: async (id) => {
    const c = client()
    if (!c) return
    try {
      await c.removeWatchedChannel(id)
      set((s) => ({ view: s.view && { ...s.view, channels: s.view.channels.filter((ch) => ch.id !== id) } }))
    } catch (err) {
      notifyError(err, 'channels.remove')
    }
  },

  check: async (id) => {
    const c = client()
    if (!c || get().checking.includes(id)) return
    set((s) => ({ checking: [...s.checking, id] }))
    try {
      const res = await c.checkChannel(id)
      for (const item of res.items ?? []) if (item.task) useEngineStore.getState().addTask(item.task)
      if (res.error_code) notifyError({ code: res.error_code }, 'channels.check')
      await get().load()
    } catch (err) {
      notifyError(err, 'channels.check')
    } finally {
      set((s) => ({ checking: s.checking.filter((x) => x !== id) }))
    }
  },

  checkAll: async () => {
    const ids = (get().view?.channels ?? []).filter((ch) => ch.enabled).map((ch) => ch.id)
    for (const id of ids) await get().check(id)
  },
}))
