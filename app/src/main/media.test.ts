import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { handleMediaRequest, parseMediaTarget, parseMediaUrl, parseRange } from './media'

describe('parseMediaUrl', () => {
  it('accepts only project video URLs', () => {
    expect(parseMediaUrl('streamcut-media://project/%D0%9C%D0%BE%D0%B9%20%D1%81%D1%82%D1%80%D0%B8%D0%BC/video')).toBe('Мой стрим')
    expect(parseMediaUrl('streamcut-media://project/abc/video?x=1')).toBe('abc')
    for (const bad of [
      'streamcut-media://project/abc/audio',
      'streamcut-media://file/C:/Windows/win.ini',
      'streamcut-media://project/..%2F..%2Fetc/video',
      'streamcut-media://project/a%5Cb/video',
      'streamcut-media://project/abc/video/extra',
      'https://project/abc/video',
      'not a url',
    ]) {
      expect(parseMediaUrl(bad), bad).toBeNull()
    }
  })
})

describe('parseMediaTarget', () => {
  it('accepts editor proxies with plain-token parts only', () => {
    expect(parseMediaTarget('streamcut-media://project/abc/proxy/funny-111/0123abcd')).toEqual({
      id: 'abc', kind: 'proxy', momentId: 'funny-111', key: '0123abcd',
    })
    for (const bad of [
      'streamcut-media://project/abc/proxy/..%2F..%2Fx/key',
      'streamcut-media://project/abc/proxy/m.mp4/key',
      'streamcut-media://project/abc/proxy/m',
      'streamcut-media://project/abc/proxy/m/k/extra',
    ]) {
      expect(parseMediaTarget(bad), bad).toBeNull()
    }
    expect(parseMediaUrl('streamcut-media://project/abc/proxy/m/k')).toBeNull() // not the source video
  })

  it('accepts only engine-made music asset names', () => {
    expect(parseMediaTarget('streamcut-media://project/abc/music/music-1733.mp3')).toEqual({
      id: 'abc', kind: 'music', name: 'music-1733.mp3',
    })
    for (const bad of [
      'streamcut-media://project/abc/music/banner-1.png',
      'streamcut-media://project/abc/music/..%2Fproject.json',
      'streamcut-media://project/abc/music/music-1.exe',
      'streamcut-media://project/abc/music/music-1.mp3/x',
    ]) {
      expect(parseMediaTarget(bad), bad).toBeNull()
    }
  })
})

describe('parseRange', () => {
  it('handles open, closed, suffix and invalid ranges', () => {
    expect(parseRange('bytes=0-99', 1000)).toEqual([0, 99])
    expect(parseRange('bytes=500-', 1000)).toEqual([500, 999])
    expect(parseRange('bytes=-100', 1000)).toEqual([900, 999])
    expect(parseRange('bytes=900-5000', 1000)).toEqual([900, 999])
    expect(parseRange('bytes=2000-', 1000)).toBeNull()
    expect(parseRange('items=0-1', 1000)).toBeNull()
    expect(parseRange(null, 1000)).toBeNull()
  })
})

describe('handleMediaRequest', () => {
  const dir = mkdtempSync(join(tmpdir(), 'sc-media-'))
  writeFileSync(join(dir, 'source.mp4'), Buffer.from('0123456789'))
  writeFileSync(join(dir, 'secret.txt'), 'nope')
  const engine = { url: 'http://127.0.0.1:1', token: 't' }
  const fetchProject = (video: string | null) =>
    vi.fn(async () => new Response(JSON.stringify({ dir, paths: { video } }), { status: 200 }))

  it('serves the project video with Range support', async () => {
    const fetchFn = fetchProject('source.mp4')
    const res = await handleMediaRequest(
      new Request('streamcut-media://project/p1/video', { headers: { Range: 'bytes=2-5' } }),
      engine,
      fetchFn as unknown as typeof fetch,
    )
    expect(res.status).toBe(206)
    expect(res.headers.get('Content-Range')).toBe('bytes 2-5/10')
    expect(res.headers.get('Content-Type')).toBe('video/mp4')
    expect(await res.text()).toBe('2345')
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:1/projects/p1')
    expect((init.headers as Record<string, string>)['X-Engine-Token']).toBe('t')
  })

  it('refuses non-video files and unknown shapes', async () => {
    const res = await handleMediaRequest(new Request('streamcut-media://project/p1/video'), engine, fetchProject('secret.txt') as unknown as typeof fetch)
    expect(res.status).toBe(404)
    const bad = await handleMediaRequest(new Request('streamcut-media://file/x/video'), engine, fetchProject('source.mp4') as unknown as typeof fetch)
    expect(bad.status).toBe(403)
  })

  it('fast mode: plays the light preview while there is no full video', async () => {
    writeFileSync(join(dir, 'preview.mp4'), Buffer.from('ab'))
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ dir, paths: { video: null, preview: 'preview.mp4' } }), { status: 200 }))
    const res = await handleMediaRequest(new Request('streamcut-media://project/p1/video'), engine, fetchFn as unknown as typeof fetch)
    expect(res.status).toBe(200)
    expect(await res.text()).toBe('ab')
  })

  it('needs a running engine', async () => {
    const res = await handleMediaRequest(new Request('streamcut-media://project/p1/video'), { url: null, token: null })
    expect(res.status).toBe(404)
  })
})
