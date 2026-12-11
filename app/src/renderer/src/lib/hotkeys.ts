// One table of keyboard shortcuts for the whole app (Settings shows it) and the J/K/L shuttle of the players.
// Keys are matched by e.code (the physical key), so they work in any keyboard layout.

/** Keys typed into a field are text, not shortcuts. */
export function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || !el.tagName) return false
  const tag = el.tagName
  if (tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable) return true
  if (tag !== 'INPUT') return false
  // checkboxes, ranges and buttons keep the shortcuts working
  const type = (el as HTMLInputElement).type
  return !['checkbox', 'radio', 'range', 'button', 'submit', 'color'].includes(type)
}

export type HotkeyScope = 'player' | 'editor' | 'moments'

/** keys: labels shown in Settings; action: i18n key hotkeys.actions.<action>. */
export const HOTKEYS: { scope: HotkeyScope; keys: string[]; action: string }[] = [
  { scope: 'player', keys: ['Space'], action: 'play' },
  { scope: 'player', keys: ['L'], action: 'forward' },
  { scope: 'player', keys: ['J'], action: 'backward' },
  { scope: 'player', keys: ['K'], action: 'pause' },
  { scope: 'player', keys: ['K + J', 'K + L'], action: 'frame' },
  { scope: 'player', keys: ['←', '→'], action: 'step' },
  { scope: 'player', keys: ['I', 'O'], action: 'inOut' },
  { scope: 'moments', keys: ['↑', '↓'], action: 'prevNext' },
  { scope: 'moments', keys: ['Enter'], action: 'select' },
  { scope: 'editor', keys: ['S'], action: 'split' },
  { scope: 'editor', keys: ['Delete'], action: 'delete' },
  { scope: 'editor', keys: ['Ctrl + Z'], action: 'undo' },
  { scope: 'editor', keys: ['Ctrl + Y', 'Ctrl + Shift + Z'], action: 'redo' },
]

export const SHUTTLE_RATES = [1, 2, 4] as const

export interface ShuttleTarget {
  video(): HTMLVideoElement | null
  time(): number
  seek(t: number): void
  /** Where reverse play stops (the clip's start). */
  min?(): number
}

/**
 * J/K/L as in video editors. L plays forward, each press faster (1x -> 2x -> 4x); J plays backward the
 * same way (<video> cannot play at a negative rate, so it steps back every tick); K stops. Holding K,
 * J / L move by one frame. Pressing the other direction starts it again at 1x.
 */
export class Shuttle {
  dir: -1 | 0 | 1 = 0
  level = 0
  private kHeld = false
  private timer: ReturnType<typeof setInterval> | null = null

  constructor(private target: ShuttleTarget, private frame = 1 / 30, private tickMs = 100) {}

  get rate(): number {
    return this.dir * SHUTTLE_RATES[this.level]
  }

  get active(): boolean {
    return this.dir !== 0
  }

  keyDown(code: string): void {
    if (code === 'KeyK') {
      this.kHeld = true
      this.stop()
      return
    }
    if (code !== 'KeyJ' && code !== 'KeyL') return
    const d = code === 'KeyL' ? 1 : -1
    if (this.kHeld) {
      this.stop()
      this.target.seek(this.target.time() + d * this.frame)
      return
    }
    if (this.dir === d) this.level = Math.min(this.level + 1, SHUTTLE_RATES.length - 1)
    else {
      this.clearTimer()
      this.dir = d
      this.level = 0
    }
    const v = this.target.video()
    if (d === 1) {
      if (!v) return
      v.playbackRate = SHUTTLE_RATES[this.level]
      if (v.paused) void v.play()?.catch(() => undefined) // interrupted by a pause / seek: expected
    } else {
      v?.pause()
      this.startReverse()
    }
  }

  keyUp(code: string): void {
    if (code === 'KeyK') this.kHeld = false
  }

  /** Stop and back to normal speed (K, Space, leaving the screen). */
  stop(): void {
    this.clearTimer()
    this.dir = 0
    this.level = 0
    const v = this.target.video()
    if (v) {
      v.pause()
      v.playbackRate = 1
    }
  }

  private startReverse(): void {
    if (this.timer) return
    this.timer = setInterval(() => {
      const lo = this.target.min?.() ?? 0
      const t = this.target.time() - (this.tickMs / 1000) * SHUTTLE_RATES[this.level]
      if (t <= lo) {
        this.target.seek(lo)
        this.stop()
        return
      }
      this.target.seek(t)
    }, this.tickMs)
  }

  private clearTimer(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
  }
}
