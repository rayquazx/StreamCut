import { describe, expect, it, vi } from 'vitest'
import { ENGINE_TOKEN_HEADER } from '@streamcut/shared'
import { createEngineClient, EngineApiError } from './engineClient'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('engine client', () => {
  it('sends the token header and JSON body', async () => {
    const fetchFn = vi.fn(async () => json(200, { id: 't1' }))
    const client = createEngineClient('http://127.0.0.1:9', 'secret', fetchFn as unknown as typeof fetch)
    await client.startDemoTask({ duration_s: 1 })

    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:9/tasks/demo')
    expect(init.method).toBe('POST')
    expect((init.headers as Record<string, string>)[ENGINE_TOKEN_HEADER]).toBe('secret')
    expect(JSON.parse(String(init.body))).toEqual({ duration_s: 1 })
  })

  it('maps engine errors to EngineApiError with code', async () => {
    const fetchFn = async () => json(404, { code: 'task_not_found', message: 'nope' })
    const client = createEngineClient('http://x', 't', fetchFn as typeof fetch)
    await expect(client.cancelTask('a')).rejects.toMatchObject({ code: 'task_not_found', status: 404 })
  })

  it('maps fetch failures to a network error', async () => {
    const fetchFn = async () => {
      throw new TypeError('Failed to fetch')
    }
    const client = createEngineClient('http://x', 't', fetchFn as typeof fetch)
    const err = await client.health().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(EngineApiError)
    expect((err as EngineApiError).code).toBe('network')
  })
})
