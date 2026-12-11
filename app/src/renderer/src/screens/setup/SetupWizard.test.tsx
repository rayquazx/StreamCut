import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { AiDeviceStatus, AppSettings, EncoderInfo, GpuView, ModelInfo, SettingsView, SystemSnapshot, ToolsStatus } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import i18n from '../../i18n'
import { useEngineStore } from '../../store/engine'
import { useSettingsStore } from '../../store/settings'
import { useSetupStore } from '../../store/setup'
import { hardwareEncoder, recommendedModel, useWizardStore } from '../../store/wizard'
import { makeTask } from '../../test/fixtures'
import { SetupWizard } from './SetupWizard'

const MB = 1024 ** 2
const GB = 1024 ** 3

const view: SettingsView = {
  settings: {
    language: 'ru', speech_language: 'auto', whisper_model: 'small', projects_dir: null, cache_dir: null, export_dir: null,
    encoder: 'auto', gpu: 'auto', cpu_limit: 100, ram_limit_gb: null, priority: 'normal', parallel_exports: 1,
    max_parallel_downloads: 2, max_parallel_analyses: 1, check_updates: true, update_channel: 'beta', background_render: true, close_to_tray: false, watch_interval_min: 60,
    ai_device: 'auto', llm_provider: 'off', llm_base_url: null, llm_model: null, ollama_url: 'http://127.0.0.1:11434', ollama_model: 'qwen2.5:7b-instruct', setup_completed: false,
  },
  projects_dir: 'C:/p', export_dir: 'C:/e', cache_dir: null, cpu_count: 16, ram_total_gb: 31.6, threads: 16,
}

const models: ModelInfo[] = [
  { id: 'whisper-small', kind: 'whisper', approx_bytes: 480 * MB, installed: false },
  { id: 'whisper-medium', kind: 'whisper', approx_bytes: 1500 * MB, installed: false },
  { id: 'whisper-turbo', kind: 'whisper', approx_bytes: 1600 * MB, installed: false },
  { id: 'yamnet', kind: 'events', approx_bytes: 14 * MB, installed: true },
  { id: 'sentiment', kind: 'sentiment', approx_bytes: 136 * MB, installed: true },
  { id: 'yunet', kind: 'faces', approx_bytes: 1 * MB, installed: true },
  { id: 'cuda-runtime', kind: 'runtime', approx_bytes: 527 * MB, installed: false },
]
const tool = (available: boolean) => ({ available, version: available ? '9.1' : null, path: null })
const tools: ToolsStatus = { ffmpeg: tool(true), ffprobe: tool(true), ytdlp: tool(true), projects_dir: 'C:/p' }
const encoders: EncoderInfo[] = [
  { id: 'h264_nvenc', kind: 'nvenc', codec: 'h264', label: 'NVIDIA NVENC', available: true },
  { id: 'libx264', kind: 'cpu', codec: 'h264', label: 'CPU (libx264)', available: true },
]
const system = { disks: [{ path: 'C:\\', free_bytes: 200 * GB, total_bytes: 1000 * GB }] } as unknown as SystemSnapshot
const ai = (patch: Partial<AiDeviceStatus> = {}): AiDeviceStatus => ({
  supported: true, cuda_devices: 1, runtime_installed: false, runtime_bytes: 527 * MB, last_device: null, last_error: null, ...patch,
})

let put: ReturnType<typeof vi.fn>
let download: ReturnType<typeof vi.fn>
let n = 0

function setup(opts: { gpu?: boolean } = {}) {
  const gpu = opts.gpu ?? true
  const gpus: GpuView = { adapters: gpu ? [{ name: 'NVIDIA GeForce RTX 5070', vendor: 'nvidia', kind: 'discrete' }] : [], encoder: gpu ? 'NVENC' : 'CPU' }
  put = vi.fn(async (s: AppSettings) => ({ ...view, settings: s }))
  download = vi.fn(async (id: string) => makeTask({ id: `dl-${++n}`, kind: 'model_download', ref: `model:${id}`, status: 'running' }))
  useEngineStore.setState({
    tasks: {},
    client: {
      putSettings: put, downloadModel: download,
      toolsStatus: async () => tools, listGpus: async () => gpus, getAiDevice: async () => ai(gpu ? {} : { cuda_devices: 0 }),
      listEncoders: async () => (gpu ? encoders : encoders.slice(1)), getSystem: async () => system, listModels: async () => models,
    } as unknown as EngineClient,
  })
}

const saved = () => (put.mock.calls.at(-1)?.[0] ?? {}) as AppSettings
const next = () => fireEvent.click(screen.getByRole('button', { name: /Далее/ }))

beforeEach(async () => {
  n = 0
  await i18n.changeLanguage('ru')
  useSettingsStore.setState({ view: structuredClone(view), whisperModel: 'small' })
  useSetupStore.setState({ phase: 'idle', queue: [], current: 0, taskId: null, error: null, skipped: false })
  useWizardStore.getState().reset()
  setup()
})

describe('first-run wizard', () => {
  it('recommends turbo on a GPU and small on a CPU; finds the hardware encoder', () => {
    expect(recommendedModel(true)).toBe('turbo')
    expect(recommendedModel(false)).toBe('small')
    expect(hardwareEncoder(encoders)?.kind).toBe('nvenc')
    expect(hardwareEncoder(encoders.slice(1))).toBeNull()
  })

  it('language → system → model → download with the GPU libraries, then done', async () => {
    render(<SetupWizard />)
    expect(screen.getByText('Добро пожаловать в StreamCut')).toBeTruthy()
    // 1. the interface language switches at once
    fireEvent.click(within(screen.getAllByRole('radiogroup')[0]).getByRole('radio', { name: 'English' }))
    await waitFor(() => expect(screen.getByText('Welcome to StreamCut')).toBeTruthy())
    fireEvent.click(within(screen.getAllByRole('radiogroup')[0]).getByRole('radio', { name: 'Русский' }))
    await waitFor(() => expect(screen.getByText('Добро пожаловать в StreamCut')).toBeTruthy())
    next()

    // 2. system check
    const list = await screen.findByRole('list', { name: 'Результаты проверки' })
    expect(list.textContent).toContain('9.1') // ffmpeg
    expect(list.textContent).toContain('NVIDIA GeForce RTX 5070')
    expect(list.textContent).toContain('NVIDIA NVENC')
    expect(list.textContent).toContain('200 ГБ')
    const gpuSwitch = screen.getByRole('switch', { name: 'Распознавать речь на видеокарте' })
    expect(gpuSwitch.getAttribute('aria-checked')).toBe('true') // on by default with an NVIDIA card
    next()

    // 3. model: turbo recommended for the GPU
    const turbo = screen.getByRole('radio', { name: /Large v3 Turbo/ })
    expect(turbo.getAttribute('aria-checked')).toBe('true')
    expect(within(turbo).getByText('рекомендуем')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Скачать/ }))

    // 4. download: Whisper turbo + the CUDA libraries, choices saved
    await waitFor(() => expect(download).toHaveBeenCalledWith('whisper-turbo'))
    expect(useSetupStore.getState().queue.map((m) => m.id)).toEqual(['whisper-turbo', 'cuda-runtime'])
    act(() => useEngineStore.getState().applyMessage({ type: 'task', task: makeTask({ id: 'dl-1', status: 'done', progress: 1 }) }))
    await waitFor(() => expect(download).toHaveBeenLastCalledWith('cuda-runtime'))
    act(() => useEngineStore.getState().applyMessage({ type: 'task', task: makeTask({ id: 'dl-2', status: 'done', progress: 1 }) }))
    fireEvent.click(await screen.findByRole('button', { name: /Начать работу/ }))
    await waitFor(() => expect(saved().setup_completed).toBe(true))
    expect(saved()).toMatchObject({ whisper_model: 'turbo', ai_device: 'auto', language: 'ru' })
  })

  it('without an NVIDIA card: no GPU switch, small on the CPU, no CUDA download', async () => {
    setup({ gpu: false })
    useWizardStore.setState({ step: 1 })
    render(<SetupWizard />)
    const list = await screen.findByRole('list', { name: 'Результаты проверки' })
    expect(list.textContent).toContain('на процессоре')
    expect(screen.queryByRole('switch', { name: 'Распознавать речь на видеокарте' })).toBeNull()
    next()
    expect(screen.getByRole('radio', { name: /^Small/ }).getAttribute('aria-checked')).toBe('true')
    fireEvent.click(screen.getByRole('radio', { name: /^Medium/ }))
    fireEvent.click(screen.getByRole('button', { name: /Скачать/ }))
    await waitFor(() => expect(download).toHaveBeenCalledWith('whisper-medium'))
    expect(useSetupStore.getState().queue.map((m) => m.id)).toEqual(['whisper-medium'])
    // «Позже» while downloading: the wizard closes, the download goes on in the background
    fireEvent.click(screen.getByRole('button', { name: 'Позже' }))
    await waitFor(() => expect(saved().setup_completed).toBe(true))
    expect(saved()).toMatchObject({ whisper_model: 'medium', ai_device: 'cpu' })
    expect(useSetupStore.getState().skipped).toBe(true)
  })

  it('«Пропустить настройку» on the first step keeps the defaults and downloads nothing', async () => {
    render(<SetupWizard />)
    fireEvent.click(screen.getByRole('button', { name: 'Пропустить настройку' }))
    await waitFor(() => expect(saved().setup_completed).toBe(true))
    expect(saved()).toMatchObject({ whisper_model: 'small', ai_device: 'auto' })
    expect(download).not.toHaveBeenCalled()
    expect(useSetupStore.getState().skipped).toBe(true)
  })
})
