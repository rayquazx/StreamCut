import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { HOTKEYS, isTyping, Shuttle } from './hotkeys'
import { withAlpha } from './theme'

function fakeVideo() {
  return {
    paused: true,
    playbackRate: 1,
    play: vi.fn(function (this: { paused: boolean }) {
      this.paused = false
      return Promise.resolve()
    }),
    pause: vi.fn(function (this: { paused: boolean }) {
      this.paused = true
    }),
  }
}

describe('isTyping', () => {
  it('treats text fields as typing, checkboxes and buttons not', () => {
    const el = (tag: string, type?: string) => {
      const e = document.createElement(tag)
      if (type) (e as HTMLInputElement).type = type
      return e
    }
    expect(isTyping(el('input'))).toBe(true)
    expect(isTyping(el('input', 'search'))).toBe(true)
    expect(isTyping(el('textarea'))).toBe(true)
    expect(isTyping(el('select'))).toBe(true)
    expect(isTyping(el('input', 'checkbox'))).toBe(false)
    expect(isTyping(el('input', 'range'))).toBe(false)
    expect(isTyping(el('button'))).toBe(false)
    expect(isTyping(null)).toBe(false)
    expect(isTyping(window)).toBe(false)
  })

  it('lists every action once per scope', () => {
    const ids = HOTKEYS.map((h) => `${h.scope}.${h.action}`)
    expect(new Set(ids).size).toBe(ids.length)
  })
})

describe('Shuttle (J/K/L)', () => {
  let t = 10
  let video = fakeVideo()
  const seek = vi.fn((x: number) => {
    t = x
  })
  const make = () => new Shuttle({ video: () => video as unknown as HTMLVideoElement, time: () => t, seek, min: () => 5 }, 0.04, 100)

  beforeEach(() => {
    vi.useFakeTimers()
    t = 10
    video = fakeVideo()
    seek.mockClear()
  })
  afterEach(() => vi.useRealTimers())

  it('L plays forward, each press faster; K stops at normal speed', () => {
    const s = make()
    s.keyDown('KeyL')
    expect(video.play).toHaveBeenCalledTimes(1)
    expect([s.rate, video.playbackRate]).toEqual([1, 1])
    s.keyDown('KeyL')
    s.keyDown('KeyL')
    s.keyDown('KeyL') // 4x is the top
    expect([s.rate, video.playbackRate]).toEqual([4, 4])
    s.keyDown('KeyK')
    expect(video.paused).toBe(true)
    expect([s.rate, video.playbackRate, s.active]).toEqual([0, 1, false])
  })

  it('J steps backward on a timer, faster when pressed again, and stops at the clip start', () => {
    const s = make()
    s.keyDown('KeyJ')
    expect(video.pause).toHaveBeenCalled()
    vi.advanceTimersByTime(300)
    expect(t).toBeCloseTo(9.7)
    s.keyDown('KeyJ') // 2x
    vi.advanceTimersByTime(200)
    expect(t).toBeCloseTo(9.3)
    vi.advanceTimersByTime(5000)
    expect(t).toBe(5) // min()
    expect(s.active).toBe(false)
    // the other direction starts again at 1x
    s.keyDown('KeyJ')
    s.keyDown('KeyJ')
    s.keyDown('KeyL')
    expect(s.rate).toBe(1)
    vi.advanceTimersByTime(500)
    expect(t).toBe(5) // reverse timer cleared
  })

  it('holding K, J / L move by one frame', () => {
    const s = make()
    s.keyDown('KeyK')
    s.keyDown('KeyL')
    expect(t).toBeCloseTo(10.04)
    s.keyDown('KeyJ')
    s.keyDown('KeyJ')
    expect(t).toBeCloseTo(9.96)
    expect(video.play).not.toHaveBeenCalled()
    s.keyUp('KeyK')
    s.keyDown('KeyL')
    expect(video.play).toHaveBeenCalledTimes(1)
  })
})

describe('theme colours for canvas', () => {
  it('adds alpha to a hex token, mixes other colours', () => {
    expect(withAlpha('#a78bfa', 0.75)).toBe('rgba(167, 139, 250, 0.750)')
    expect(withAlpha('#EC4899', 2)).toBe('rgba(236, 72, 153, 1.000)')
    expect(withAlpha('rgb(0 0 0)', 0.5)).toBe('color-mix(in srgb, rgb(0 0 0) 50%, transparent)')
  })
})
