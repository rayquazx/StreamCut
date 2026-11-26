// App settings live in the engine (settings.json) and apply on the fly. The whisper model used to be
// kept in localStorage: its value is carried over once, then the key is removed.
import { create } from 'zustand'
import type { AppSettings, SettingsView, WhisperModelName } from '@streamcut/shared'
import i18n from '../i18n'
import { toUiError, type UiError } from '../lib/errors'
import { useEngineStore } from './engine'

const LEGACY_KEY = 'streamcut.settings'
export const SAVE_DELAY_MS = 400

interface SettingsStore {
  view: SettingsView | null
  /** Shortcut used across the app (analysis start, model card). */
  whisperModel: WhisperModelName
  error: UiError | null
  saving: boolean
  load(): Promise<void>
  update(patch: Partial<AppSettings>): void
  setWhisperModel(model: WhisperModelName): void
  flush(): Promise<void>
}

function legacyModel(): WhisperModelName | null {
  try {
    const raw = JSON.parse(localStorage.getItem(LEGACY_KEY) ?? 'null') as { whisperModel?: string } | null
    return raw?.whisperModel === 'medium' ? 'medium' : raw?.whisperModel === 'small' ? 'small' : null
  } catch {
    return null
  }
}

function applyLanguage(lang: string): void {
  if (i18n.language !== lang) void i18n.changeLanguage(lang)
  document.documentElement.lang = lang
}

let timer: ReturnType<typeof setTimeout> | null = null
let pending: AppSettings | null = null

export const useSettingsStore = create<SettingsStore>((set, get) => {
  async function save(): Promise<void> {
    const client = useEngineStore.getState().client
    const body = pending
    pending = null
    if (!client || !body) return
    set({ saving: true })
    try {
      const view = await client.putSettings(body)
      if (!pending) set({ view, error: null })
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ saving: false })
    }
  }

  return {
    view: null,
    whisperModel: legacyModel() ?? 'small',
    error: null,
    saving: false,

    load: async () => {
      const client = useEngineStore.getState().client
      if (!client) return
      try {
        let view = await client.getSettings()
        const legacy = legacyModel()
        if (legacy) {
          if (legacy !== view.settings.whisper_model) view = await client.putSettings({ ...view.settings, whisper_model: legacy })
          try {
            localStorage.removeItem(LEGACY_KEY)
          } catch {
            // not critical
          }
        }
        set({ view, whisperModel: view.settings.whisper_model, error: null })
        applyLanguage(view.settings.language)
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    update: (patch) => {
      const view = get().view
      if (!view) return
      const settings = { ...view.settings, ...patch }
      set({ view: { ...view, settings }, whisperModel: settings.whisper_model })
      if (patch.language) applyLanguage(patch.language)
      pending = settings
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => void save(), SAVE_DELAY_MS)
    },

    setWhisperModel: (model) => {
      if (get().view) get().update({ whisper_model: model })
      else set({ whisperModel: model })
    },

    flush: async () => {
      if (timer) clearTimeout(timer)
      timer = null
      await save()
    },
  }
})
