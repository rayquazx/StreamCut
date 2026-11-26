import type { ClipComposition, Composition, CompositionAsset, CompositionPatch } from '@streamcut/shared'
import { createStore } from 'zustand'
import type { EngineClient } from '../../api/engineClient'

export const initialClip: ClipComposition = {
  layout: 'clean', ratio: 0.65, corner: 'tr', pip_size: 0.3, background: 'black',
  banner: { x: 5, y: 5 }, subtitle: { x: 15, y: 70 }, show_banner: true,
  show_subtitle: true, show_zones: true, platform: 'tiktok',
}
export const portrait = { width: 1080, height: 1920 }

interface State {
  data: Composition | null
  assets: CompositionAsset[]
  saving: boolean
  failed: boolean
}

const writes = new Map<string, Promise<void>>()

export function compositionSession(id: string, client: EngineClient) {
  const store = createStore<State>(() => ({ data: null, assets: [], saving: false, failed: false }))
  let version = 0
  let loadId = 0

  async function load() {
    const requestId = ++loadId
    const initialVersion = version
    try {
      await writes.get(id)
      const [data, assets] = await Promise.all([client.composition(id), client.assets(id)])
      if (requestId !== loadId || version !== initialVersion) return
      store.setState({ data, assets, failed: false })
    } catch {
      if (requestId === loadId && version === initialVersion) store.setState({ failed: true })
    }
  }

  function change(patch: CompositionPatch) {
    const old = store.getState().data
    if (!old) return
    const data = { ...old, ...patch, frame: patch.frame ?? old.frame, clips: { ...old.clips, ...patch.clips } }
    const current = ++version
    store.setState({ data, saving: true, failed: false })
    const next = (writes.get(id) ?? Promise.resolve()).then(async () => {
      if (current !== version) return
      try {
        await client.saveComposition(id, data)
        if (current === version) store.setState({ saving: false })
      } catch {
        if (current === version) store.setState({ saving: false, failed: true })
      }
    })
    writes.set(id, next)
    void next.then(() => { if (writes.get(id) === next) writes.delete(id) })
  }
  return { store, load, change }
}
