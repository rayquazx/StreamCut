import { describe, expect, it, vi } from 'vitest'
import type { Composition } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { compositionSession, initialClip, portrait } from './state'

describe('composition autosave', () => {
  it('reopens the last edit after rapid changes and preserves other clip positions', async () => {
    let saved: Composition = { frame: portrait, clips: { first: initialClip } }
    const client = {
      composition: async () => saved,
      assets: async () => [],
      saveComposition: vi.fn(async (_: string, patch: Composition) => { saved = patch; return saved }),
    } as unknown as EngineClient
    const session = compositionSession('project', client)
    await session.load()
    session.change({ clips: { second: { ...initialClip, banner: { x: 40, y: 15 } } } })
    session.change({ frame: { width: 800, height: 600 } })
    const reopened = compositionSession('project', client)
    await reopened.load()
    expect(reopened.store.getState().data).toMatchObject({
      frame: { width: 800, height: 600 }, clips: { first: initialClip, second: { banner: { x: 40, y: 15 } } },
    })
    expect(client.saveComposition).toHaveBeenCalledTimes(1)
  })
})
