// Pure clip-editor logic: time map (mirror of engine subtitles/timemap.py), video pieces,
// cuts, and phrase editing that keeps word timings. All times are source seconds unless noted.
import type { Cue, SubWord, TimeRange } from '@streamcut/shared'

export type Seg = [number, number]

const MIN_SEGMENT_S = 0.1
const EPS = 1e-6

/** Kept parts of [start, end] after removing cuts (same rules as the engine). */
export function keptSegments(start: number, end: number, cuts: TimeRange[]): Seg[] {
  let kept: Seg[] = [[start, end]]
  for (const c of [...cuts].sort((a, b) => a.start - b.start)) {
    const a = Math.max(c.start, start)
    const b = Math.min(c.end, end)
    if (b <= a) continue
    const next: Seg[] = []
    for (const [s, e] of kept) {
      if (b <= s || a >= e) {
        next.push([s, e])
        continue
      }
      if (a > s) next.push([s, a])
      if (b < e) next.push([b, e])
    }
    kept = next
  }
  kept = kept.filter(([s, e]) => e - s >= MIN_SEGMENT_S)
  return kept.length ? kept : [[start, Math.min(end, start + Math.max(MIN_SEGMENT_S, end - start))]]
}

export function outDuration(segs: Seg[]): number {
  return segs.reduce((acc, [s, e]) => acc + (e - s), 0)
}

/** Source -> output seconds; inside a cut -> the cut point. */
export function toOut(segs: Seg[], t: number): number {
  let acc = 0
  for (const [s, e] of segs) {
    if (t < s) return acc
    if (t <= e) return acc + (t - s)
    acc += e - s
  }
  return acc
}

/** Output -> source seconds. */
export function toSrc(segs: Seg[], t: number): number {
  let acc = 0
  for (const [s, e] of segs) {
    if (t <= acc + (e - s) + EPS) return s + Math.max(t - acc, 0)
    acc += e - s
  }
  return segs.length ? segs[segs.length - 1][1] : 0
}

/** Video pieces on the timeline: kept segments further divided by the user's split points. */
export function pieces(segs: Seg[], splits: number[]): Seg[] {
  const out: Seg[] = []
  for (const [s, e] of segs) {
    let cur = s
    for (const p of [...splits].sort((a, b) => a - b)) {
      if (p > cur + MIN_SEGMENT_S && p < e - MIN_SEGMENT_S) {
        out.push([cur, p])
        cur = p
      }
    }
    out.push([cur, e])
  }
  return out
}

/** Add a cut and merge overlapping ones. */
export function addCut(cuts: TimeRange[], a: number, b: number): TimeRange[] {
  const all = [...cuts, { start: Math.min(a, b), end: Math.max(a, b) }].sort((x, y) => x.start - y.start)
  const out: TimeRange[] = []
  for (const c of all) {
    const last = out[out.length - 1]
    if (last && c.start <= last.end + EPS) last.end = Math.max(last.end, c.end)
    else out.push({ ...c })
  }
  return out
}

// --- phrases ------------------------------------------------------------------

const norm = (w: string) => w.toLowerCase().replace(/ё/g, 'е').replace(/[^\p{L}\p{N}]+/gu, '')

export function cueText(cue: Cue): string {
  return cue.words.map((w) => w.w).join(' ')
}

/** New text for a phrase: unchanged words keep their timing, new ones share the gaps by length. */
export function retimeWords(cue: Cue, text: string): SubWord[] {
  const tokens = text.split(/\s+/).filter(Boolean)
  if (!tokens.length) return []
  const old = cue.words
  const timed: Array<SubWord | null> = []
  let j = 0
  for (const tok of tokens) {
    let hit = -1
    for (let k = j; k < Math.min(old.length, j + 3); k++) {
      if (norm(old[k].w) === norm(tok)) {
        hit = k
        break
      }
    }
    if (hit >= 0) {
      timed.push({ ...old[hit], w: tok })
      j = hit + 1
    } else timed.push(null)
  }
  if (tokens.length === old.length && timed.every((w) => w === null)) {
    // same number of words, all retyped: keep timings by position
    return tokens.map((tok, i) => ({ ...old[i], w: tok }))
  }
  const start = old[0]?.s ?? cue.start
  const end = old[old.length - 1]?.e ?? cue.end
  const out: SubWord[] = []
  let i = 0
  while (i < tokens.length) {
    if (timed[i]) {
      out.push(timed[i] as SubWord)
      i++
      continue
    }
    let k = i
    while (k < tokens.length && !timed[k]) k++
    const from = out.length ? out[out.length - 1].e : start
    const to = k < tokens.length ? (timed[k] as SubWord).s : end
    const span = Math.max(to - from, 0.08 * (k - i))
    const total = tokens.slice(i, k).reduce((a, w) => a + w.length + 1, 0)
    let t = from
    for (let m = i; m < k; m++) {
      const d = (span * (tokens[m].length + 1)) / total
      out.push({ w: tokens[m], s: round(t), e: round(t + d), accent: false })
      t += d
    }
    i = k
  }
  return out
}

export function setCueText(cue: Cue, text: string): Cue {
  const words = retimeWords(cue, text)
  if (!words.length) return { ...cue, words }
  return { ...cue, words, start: Math.min(cue.start, words[0].s), end: Math.max(cue.end, words[words.length - 1].e) }
}

/** Split after word `index` (the second part starts at the next word). */
export function splitCue(cue: Cue, index: number): [Cue, Cue] | null {
  if (index < 0 || index >= cue.words.length - 1) return null
  const a = cue.words.slice(0, index + 1)
  const b = cue.words.slice(index + 1)
  return [
    { id: `${cue.id}a`, start: cue.start, end: b[0].s, words: a },
    { id: `${cue.id}b`, start: b[0].s, end: cue.end, words: b },
  ]
}

export function mergeCues(a: Cue, b: Cue): Cue {
  return { id: a.id, start: Math.min(a.start, b.start), end: Math.max(a.end, b.end), words: [...a.words, ...b.words] }
}

/** One accent word per phrase: toggles word `index`. */
export function toggleAccent(cue: Cue, index: number): Cue {
  const on = !cue.words[index]?.accent
  return { ...cue, words: cue.words.map((w, i) => ({ ...w, accent: on && i === index })) }
}

export function newCue(at: number, text: string): Cue {
  const id = `u${Math.round(at * 100)}-${Date.now() % 100000}`
  return { id, start: round(at), end: round(at + 1.5), words: [{ w: text, s: round(at), e: round(at + 1.2), accent: false }] }
}

/** Move a phrase edge; words are clamped inside. */
export function setCueBounds(cue: Cue, start: number, end: number): Cue {
  const s = Math.min(start, end - 0.1)
  const words = cue.words.map((w) => ({ ...w, s: clamp(w.s, s, end), e: clamp(w.e, s, end) }))
  return { ...cue, start: round(s), end: round(end), words }
}

export function clamp(v: number, lo: number, hi: number): number {
  return Math.min(Math.max(v, lo), hi)
}

function round(v: number): number {
  return Math.round(v * 1000) / 1000
}

/** How close (seconds) a dragged trim handle must come to a word boundary to stick to it. */
export const SNAP_S = 0.25

/**
 * Snap a clip start/end to a word boundary: never inside a word (inside -> that word's
 * start for the clip start, its end for the clip end), and near a boundary -> onto it.
 * `words` are sorted source-time ranges.
 */
export function snapToWord(t: number, words: TimeRange[], side: 'start' | 'end', threshold = SNAP_S): number {
  let best = t
  let bestD = threshold
  for (const w of words) {
    if (w.start > t + threshold) break
    if (t > w.start && t < w.end) return side === 'start' ? w.start : w.end
    const edge = side === 'start' ? w.start : w.end
    const d = Math.abs(edge - t)
    if (d <= bestD) {
      best = edge
      bestD = d
    }
  }
  return best
}
