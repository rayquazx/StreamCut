// The channel watcher queued new VODs: a toast, a system notification when the window is hidden, fresh lists.
import { useEffect } from 'react'
import i18n from '../i18n'
import { useChannelsStore } from '../store/channels'
import { useEngineStore } from '../store/engine'
import { useNotifications } from '../store/notifications'
import { useProjectStore } from '../store/project'

export function useWatchNotifications(): void {
  useEffect(
    () =>
      useEngineStore.subscribe((state, prev) => {
        const ev = state.lastWatch
        if (!ev || ev === prev.lastWatch) return
        for (const item of ev.queued) if (item.task) useEngineStore.getState().addTask(item.task)
        const text = i18n.t('screens.channels.newVods', { count: ev.queued.length, channel: ev.channel })
        useNotifications.getState().push({ kind: 'info', text, context: 'channels.watch' })
        void window.streamcut?.notify('StreamCut', text)
        void useProjectStore.getState().loadRecent()
        if (useChannelsStore.getState().view) void useChannelsStore.getState().load()
      }),
    [],
  )
}
