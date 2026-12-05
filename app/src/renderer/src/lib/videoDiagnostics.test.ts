import { afterEach, describe, expect, it, vi } from 'vitest'
import { codecSupport, watchVideo } from './videoDiagnostics'

function fakeVideo(width: number, height: number) {
  const v = document.createElement('video')
  Object.defineProperty(v, 'videoWidth', { value: width })
  Object.defineProperty(v, 'videoHeight', { value: height })
  Object.defineProperty(v, 'duration', { value: 16 })
  v.canPlayType = (t: string) => (t.includes('avc1') ? 'probably' : '')
  return v
}

describe('videoDiagnostics', () => {
  afterEach(() => vi.restoreAllMocks())

  it('summarises codec support', () => {
    expect(codecSupport(fakeVideo(1, 1))).toBe('avc1=probably hvc1= av01=')
  })

  it('warns when metadata loads without video frames', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const v = fakeVideo(0, 0)
    const stop = watchVideo(v, 'editor')
    v.dispatchEvent(new Event('loadedmetadata'))
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('[video:editor] no video frames (0x0)'))
    stop()
    v.dispatchEvent(new Event('loadedmetadata'))
    expect(warn).toHaveBeenCalledTimes(1)
  })

  it('stays quiet (no warning) for a normal frame size', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    vi.spyOn(console, 'info').mockImplementation(() => undefined)
    const v = fakeVideo(540, 960)
    watchVideo(v, 'editor')
    v.dispatchEvent(new Event('loadedmetadata'))
    expect(warn).not.toHaveBeenCalled()
  })
})
