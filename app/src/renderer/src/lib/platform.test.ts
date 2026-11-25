import { describe, expect, it } from 'vitest'
import { platformOfUrl } from './platform'

describe('platformOfUrl', () => {
  it.each([
    ['https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=90', 'youtube'],
    ['youtu.be/dQw4w9WgXcQ?t=1m', 'youtube'],
    ['https://m.twitch.tv/videos/123?t=1h2m3s', 'twitch'],
    ['https://clips.twitch.tv/Slug', 'twitch'],
    ['kick.com/video/abc', 'kick'],
    ['https://vimeo.com/1', null],
    ['hello world', null],
    ['', null],
  ])('%s -> %s', (url, platform) => {
    expect(platformOfUrl(url)).toBe(platform)
  })
})
