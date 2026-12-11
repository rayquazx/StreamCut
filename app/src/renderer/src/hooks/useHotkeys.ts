// Window-wide shortcuts of a screen: bindings by e.code ('Space', 'KeyJ', 'ArrowUp'), 'Mod+KeyZ' for
// Ctrl / Cmd, 'up:KeyK' for a key release. Ignored while typing in a field and with Alt held.
// A handler returning false lets the key do its usual thing (no preventDefault).
import { useEffect, useRef } from 'react'
import { isTyping } from '../lib/hotkeys'

export type HotkeyHandler = (e: KeyboardEvent) => boolean | void
export type HotkeyBindings = Partial<Record<string, HotkeyHandler>>

export function useHotkeys(bindings: HotkeyBindings, enabled = true): void {
  const ref = useRef(bindings)
  ref.current = bindings

  useEffect(() => {
    if (!enabled) return
    const down = (e: KeyboardEvent) => {
      if (e.altKey || isTyping(e.target)) return
      const fn = ref.current[(e.ctrlKey || e.metaKey ? 'Mod+' : '') + e.code]
      if (fn && fn(e) !== false) e.preventDefault()
    }
    const up = (e: KeyboardEvent) => {
      ref.current[`up:${e.code}`]?.(e)
    }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
    }
  }, [enabled])
}
