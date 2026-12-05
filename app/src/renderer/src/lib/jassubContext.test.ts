import { describe, expect, it, vi } from 'vitest'
import { forceSynchronizedContexts } from './jassubContext'

describe('forceSynchronizedContexts', () => {
  it('turns desynchronized off and keeps the other options', () => {
    const getContext = vi.fn(() => 'ctx')
    const proto = { getContext } as unknown as { getContext: OffscreenCanvas['getContext'] }
    forceSynchronizedContexts(proto)
    const self = {}
    const result = (proto.getContext as unknown as (this: unknown, t: string, o?: unknown) => unknown).call(self, 'webgl2', {
      alpha: true,
      premultipliedAlpha: true,
      desynchronized: true,
    })
    expect(result).toBe('ctx')
    expect(getContext).toHaveBeenCalledWith('webgl2', { alpha: true, premultipliedAlpha: true, desynchronized: false })
    expect(getContext.mock.contexts[0]).toBe(self)
  })

  it('passes calls without options through and patches only once', () => {
    const getContext = vi.fn()
    const proto = { getContext } as unknown as { getContext: OffscreenCanvas['getContext'] }
    forceSynchronizedContexts(proto)
    const once = proto.getContext
    forceSynchronizedContexts(proto)
    expect(proto.getContext).toBe(once)
    ;(proto.getContext as unknown as (t: string) => unknown)('2d')
    expect(getContext).toHaveBeenCalledWith('2d', undefined)
  })

  it('does nothing without OffscreenCanvas', () => {
    expect(() => forceSynchronizedContexts(undefined)).not.toThrow()
  })
})
