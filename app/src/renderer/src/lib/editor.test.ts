import { describe, expect, it } from 'vitest'
import type { Cue } from '@streamcut/shared'
import { addCut, keptSegments, mergeCues, outDuration, pieces, retimeWords, setCueText, snapToWord, splitCue, toggleAccent, toOut, toSrc } from './editor'

const cue: Cue = {
  id: 'c', start: 10, end: 12,
  words: [
    { w: 'Привет,', s: 10, e: 10.4, accent: false },
    { w: 'как', s: 10.5, e: 10.8, accent: false },
    { w: 'дела', s: 10.9, e: 11.5, accent: true },
  ],
}

describe('time map (mirror of the engine)', () => {
  it('keeps parts outside cuts and maps both ways', () => {
    const segs = keptSegments(100, 130, [{ start: 110, end: 115 }, { start: 128, end: 140 }])
    expect(segs).toEqual([[100, 110], [115, 128]])
    expect(outDuration(segs)).toBe(23)
    expect(toOut(segs, 112)).toBe(10) // inside a cut -> the cut point
    expect(toOut(segs, 120)).toBe(15)
    for (const t of [0, 4.5, 10, 12.25, 23]) expect(toOut(segs, toSrc(segs, t))).toBeCloseTo(t)
  })

  it('splits pieces at user split points and merges cuts', () => {
    expect(pieces([[0, 10], [12, 20]], [5, 15, 11])).toEqual([[0, 5], [5, 10], [12, 15], [15, 20]])
    expect(addCut([{ start: 1, end: 3 }], 2, 5)).toEqual([{ start: 1, end: 5 }])
  })
})

describe('phrase editing', () => {
  it('keeps timings of unchanged words when fixing a typo', () => {
    const words = retimeWords(cue, 'Привет, как дела?')
    expect(words.map((w) => [w.s, w.e])).toEqual([[10, 10.4], [10.5, 10.8], [10.9, 11.5]])
    expect(words[2].w).toBe('дела?')
    expect(words[2].accent).toBe(true)
  })

  it('shares the gap between new words by length', () => {
    const words = retimeWords(cue, 'Привет, ну как твои дела')
    expect(words.map((w) => w.w)).toEqual(['Привет,', 'ну', 'как', 'твои', 'дела'])
    expect(words[1].s).toBeCloseTo(10.4)
    expect(words[1].e).toBeLessThanOrEqual(10.5 + 1e-9)
    expect(words[3].s).toBeCloseTo(10.8) // between «как» and «дела»
    expect(words[3].e).toBeCloseTo(10.9)
  })

  it('retyping every word keeps positional timings', () => {
    expect(retimeWords(cue, 'раз два три').map((w) => w.s)).toEqual([10, 10.5, 10.9])
  })

  it('splits, merges and toggles the accent', () => {
    const [a, b] = splitCue(cue, 0)!
    expect(a.words.map((w) => w.w)).toEqual(['Привет,'])
    expect(b.start).toBe(10.5)
    expect(mergeCues(a, b).words).toHaveLength(3)
    expect(splitCue(cue, 2)).toBeNull()
    const t = toggleAccent(cue, 0)
    expect(t.words.map((w) => w.accent)).toEqual([true, false, false])
    expect(toggleAccent(t, 0).words.every((w) => !w.accent)).toBe(true)
    expect(setCueText(cue, '').words).toEqual([])
  })
})

describe('snapToWord', () => {
  const words = [{ start: 10, end: 10.4 }, { start: 10.5, end: 10.8 }, { start: 12, end: 12.6 }]
  it('never leaves a bound inside a word', () => {
    expect(snapToWord(10.2, words, 'start')).toBe(10)
    expect(snapToWord(10.2, words, 'end')).toBe(10.4)
  })
  it('sticks to a nearby boundary of the right kind and leaves far ones alone', () => {
    expect(snapToWord(11.85, words, 'start')).toBe(12)
    expect(snapToWord(10.95, words, 'end')).toBe(10.8)
    expect(snapToWord(11.4, words, 'start')).toBe(11.4)
    expect(snapToWord(11.4, [], 'end')).toBe(11.4)
  })
})
