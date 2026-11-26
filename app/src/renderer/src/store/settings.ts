// App preferences kept on this machine (engine-wide settings arrive in stage 6).
import { create } from 'zustand'
import type { WhisperModelName } from '@streamcut/shared'

const KEY = 'streamcut.settings'

interface Prefs {
  whisperModel: WhisperModelName
}

function read(): Prefs {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Prefs>
    return { whisperModel: raw.whisperModel === 'medium' ? 'medium' : 'small' }
  } catch {
    return { whisperModel: 'small' }
  }
}

interface SettingsStore extends Prefs {
  setWhisperModel(model: WhisperModelName): void
}

export const useSettingsStore = create<SettingsStore>((set) => ({
  ...read(),
  setWhisperModel: (whisperModel) => {
    set({ whisperModel })
    try {
      localStorage.setItem(KEY, JSON.stringify({ whisperModel }))
    } catch {
      // not critical
    }
  },
}))
