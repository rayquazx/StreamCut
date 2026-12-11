// First-run wizard: language → system check (ffmpeg, GPU, disk, updates) → speech model → download.
// Shown while settings.setup_completed is false (a new install). The choices go to the engine
// settings as they are made; the download step reuses the model queue of store/setup.ts.
import { create } from 'zustand'
import type { AiDeviceStatus, EncoderInfo, GpuView, ModelInfo, SystemSnapshot, ToolsStatus, WhisperModelName } from '@streamcut/shared'
import { useEngineStore } from './engine'
import { useSettingsStore } from './settings'
import { useSetupStore } from './setup'
import { logWarn } from '../lib/notify'

export const WIZARD_STEPS = ['language', 'system', 'model', 'download'] as const
export type WizardStep = (typeof WIZARD_STEPS)[number]

/** What the system step found; a part is null when the engine could not tell. */
export interface SystemCheck {
  tools: ToolsStatus | null
  gpus: GpuView | null
  ai: AiDeviceStatus | null
  encoders: EncoderInfo[] | null
  system: SystemSnapshot | null
  models: ModelInfo[] | null
}

/** Whisper on the GPU is offered when the OS supports it and an NVIDIA card is visible. */
export function gpuAvailable(ai: AiDeviceStatus | null | undefined): boolean {
  return !!ai && ai.supported && ai.cuda_devices > 0
}

/** turbo is fast and accurate on a GPU but slow on a CPU, where small is the balanced choice. */
export function recommendedModel(useGpu: boolean): WhisperModelName {
  return useGpu ? 'turbo' : 'small'
}

/** Hardware encoder that export will use, or null for the CPU (libx264). */
export function hardwareEncoder(encoders: EncoderInfo[] | null | undefined): EncoderInfo | null {
  return encoders?.find((e) => e.available && e.kind !== 'cpu' && e.codec === 'h264') ?? null
}

interface WizardStore {
  step: number
  check: SystemCheck | null
  checking: boolean
  useGpu: boolean
  /** null = follow the recommendation. */
  model: WhisperModelName | null
  reset(): void
  next(): void
  back(): void
  loadSystem(): Promise<void>
  setUseGpu(on: boolean): void
  setModel(model: WhisperModelName): void
  /** Save the choices and queue the downloads (step «Загрузка»). */
  startDownload(): Promise<void>
  /** Done (or «Позже» on the download step): the wizard does not show again. */
  finish(): Promise<void>
  /** «Пропустить настройку»: keep what was chosen, models download on the first analysis. */
  skipAll(): Promise<void>
}

const initial = { step: 0, check: null, checking: false, useGpu: false, model: null }

export function chosenModel(s: Pick<WizardStore, 'model' | 'useGpu'>): WhisperModelName {
  return s.model ?? recommendedModel(s.useGpu)
}

async function settle<T>(p: Promise<T> | undefined, what: string): Promise<T | null> {
  try {
    return p ? await p : null
  } catch (err) {
    logWarn('wizard.system', `cannot read ${what}`, err) // the step shows «не удалось проверить»
    return null
  }
}

export const useWizardStore = create<WizardStore>((set, get) => {
  function saveChoices(): void {
    const settings = useSettingsStore.getState()
    if (!settings.view) return
    settings.update({ whisper_model: chosenModel(get()), ai_device: get().useGpu ? 'auto' : 'cpu' })
  }

  async function complete(): Promise<void> {
    const settings = useSettingsStore.getState()
    if (settings.view) settings.update({ setup_completed: true })
    await settings.flush()
    set({ step: 0 })
  }

  return {
    ...initial,

    reset: () => set({ ...initial }),
    next: () => set({ step: Math.min(get().step + 1, WIZARD_STEPS.length - 1) }),
    back: () => set({ step: Math.max(get().step - 1, 0) }),

    loadSystem: async () => {
      const client = useEngineStore.getState().client
      if (!client || get().checking) return
      set({ checking: true })
      const [tools, gpus, ai, encoders, system, models] = await Promise.all([
        settle(client.toolsStatus(), 'tools'),
        settle(client.listGpus(), 'gpus'),
        settle(client.getAiDevice(), 'ai device'),
        settle(client.listEncoders(), 'encoders'),
        settle(client.getSystem(), 'system'),
        settle(client.listModels(), 'models'),
      ])
      const first = get().check === null
      set({ check: { tools, gpus, ai, encoders, system, models }, checking: false })
      if (first) set({ useGpu: gpuAvailable(ai) }) // default: the GPU when there is one
    },

    setUseGpu: (useGpu) => set({ useGpu }),
    setModel: (model) => set({ model }),

    startDownload: async () => {
      saveChoices()
      set({ step: WIZARD_STEPS.indexOf('download') })
      const s = get()
      const extra = s.useGpu && !s.check?.ai?.runtime_installed ? ['cuda-runtime'] : []
      useSetupStore.setState({ skipped: false })
      await useSetupStore.getState().check(chosenModel(s), extra)
    },

    finish: async () => {
      // still downloading: let it finish in the background, the app does not stop for it
      if (useSetupStore.getState().phase !== 'done') useSetupStore.getState().skip()
      await complete()
    },

    skipAll: async () => {
      if (get().check) saveChoices() // skipped on the first step: keep the defaults (auto device, small)
      useSetupStore.getState().skip()
      await complete()
    },
  }
})
