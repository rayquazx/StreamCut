import { describe, expect, it } from 'vitest'
import { gpuSwitch, videoSwitches } from './runtime'

describe('videoSwitches', () => {
  it('turns off hardware video decode and video overlays on Windows', () => {
    expect(videoSwitches('win32', {})).toEqual(['disable-accelerated-video-decode', 'disable-direct-composition-video-overlays'])
  })

  it('keeps the hardware path with STREAMCUT_HW_VIDEO=1', () => {
    expect(videoSwitches('win32', { STREAMCUT_HW_VIDEO: '1' })).toEqual([])
  })

  it('changes nothing on macOS', () => {
    expect(videoSwitches('darwin', {})).toEqual([])
  })
})

describe('gpuSwitch', () => {
  it('maps the Settings choice to a Chromium switch', () => {
    expect(gpuSwitch('discrete')).toBe('force_high_performance_gpu')
    expect(gpuSwitch('integrated')).toBe('force_low_power_gpu')
    expect(gpuSwitch('auto')).toBeNull()
  })
})
