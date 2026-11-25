import { describe, expect, it } from 'vitest'
import { etaParts, formatBytes, formatDuration, qualityLabel } from './format'

describe('format', () => {
  it('formats bytes with a locale decimal separator', () => {
    expect(formatBytes(1503238553)).toBe('1,4 ГБ')
    expect(formatBytes(1503238553, 'en')).toBe('1.4 GB')
    expect(formatBytes(512)).toBe('512 Б')
    expect(formatBytes(150 * 1024 * 1024)).toBe('150 МБ')
    expect(formatBytes(null)).toBe('—')
  })

  it('formats durations', () => {
    expect(formatDuration(2772)).toBe('46:12')
    expect(formatDuration(3723)).toBe('1:02:03')
    expect(formatDuration(5)).toBe('0:05')
    expect(formatDuration(undefined)).toBe('—')
  })

  it('rounds eta', () => {
    expect(etaParts(20)).toEqual({ unit: 'seconds', count: 20 })
    expect(etaParts(170)).toEqual({ unit: 'minutes', count: 3 })
    expect(etaParts(5400)).toEqual({ unit: 'hours', count: 1.5 })
    expect(etaParts(null)).toBeNull()
  })

  it('builds quality labels', () => {
    expect(qualityLabel(1080, 60)).toBe('1080p60')
    expect(qualityLabel(1080, 29.97)).toBe('1080p')
    expect(qualityLabel(null, 30)).toBeNull()
  })
})
