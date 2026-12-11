import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { AiDeviceStatus, LlmStatus, SettingsView } from '@streamcut/shared'
import type { EngineClient } from '../api/engineClient'
import { EngineApiError } from '../api/engineClient'
import { useEngineStore } from '../store/engine'
import { useSettingsStore } from '../store/settings'
import { AiDeviceCard, LlmCard } from './AiCards'

const view: SettingsView = {
  settings: {
    language: 'ru', speech_language: 'auto', whisper_model: 'small', projects_dir: null, cache_dir: null, export_dir: null,
    encoder: 'auto', gpu: 'auto', cpu_limit: 100, ram_limit_gb: null, priority: 'normal', parallel_exports: 1,
    max_parallel_downloads: 2, max_parallel_analyses: 1, check_updates: true, update_channel: 'beta', background_render: true, close_to_tray: false, watch_interval_min: 60,
    ai_device: 'auto', llm_provider: 'off', llm_base_url: null, llm_model: null, ollama_url: 'http://127.0.0.1:11434', ollama_model: 'qwen2.5:7b-instruct', setup_completed: true,
  },
  projects_dir: 'C:/p', export_dir: 'C:/e', cache_dir: null, cpu_count: 16, ram_total_gb: 31.6, threads: 16,
}

const device = (patch: Partial<AiDeviceStatus> = {}): AiDeviceStatus => ({
  supported: true, cuda_devices: 1, runtime_installed: false, runtime_bytes: 553_162_896, last_device: null, last_error: null, ...patch,
})

const llmStatus = (ollama: Partial<LlmStatus['ollama']> = {}): LlmStatus => ({
  provider: 'auto', active: null, reason: null,
  ollama: { running: false, version: null, models: [], model: 'qwen2.5:7b-instruct', has_model: false, ...ollama },
})

let secrets: { status: ReturnType<typeof vi.fn>; setLlmKey: ReturnType<typeof vi.fn> }

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  useSettingsStore.setState({ view: structuredClone(view) })
  secrets = { status: vi.fn(async () => ({ available: true, llmKey: false })), setLlmKey: vi.fn(async (k: string | null) => ({ available: true, llmKey: Boolean(k) })) }
  ;(window as unknown as { streamcut: unknown }).streamcut = { secrets, log: vi.fn() }
})
afterEach(() => {
  vi.useRealTimers()
  delete (window as unknown as { streamcut?: unknown }).streamcut
})

describe('AiDeviceCard', () => {
  it('offers the CUDA download when an NVIDIA GPU is there, and switches the device', async () => {
    const downloadModel = vi.fn(async () => ({ id: 't1' }))
    useEngineStore.setState({ tasks: {}, client: { getAiDevice: vi.fn(async () => device()), downloadModel, putSettings: vi.fn(async (s) => ({ ...view, settings: s })) } as unknown as EngineClient })
    render(<AiDeviceCard />)
    fireEvent.click(await screen.findByRole('button', { name: /Скачать библиотеки CUDA/ }))
    await waitFor(() => expect(downloadModel).toHaveBeenCalledWith('cuda-runtime'))
    fireEvent.click(within(screen.getByRole('radiogroup')).getByRole('radio', { name: 'Процессор' }))
    expect(useSettingsStore.getState().view?.settings.ai_device).toBe('cpu')
  })

  it('tells why the last analysis ran on the CPU', async () => {
    useEngineStore.setState({ client: { getAiDevice: vi.fn(async () => device({ runtime_installed: true, last_device: 'cpu', last_error: 'no NVIDIA GPU found' })) } as unknown as EngineClient })
    render(<AiDeviceCard />)
    expect((await screen.findByTestId('ai-last-device')).textContent).toContain('no NVIDIA GPU found')
    expect(screen.getByText('Библиотеки CUDA установлены')).toBeTruthy()
  })
})

describe('LlmCard', () => {
  it('is off by default; saving a key goes to the main process, never to settings', async () => {
    const putSettings = vi.fn(async (s: SettingsView['settings']) => ({ ...view, settings: s }))
    const checkLlm = vi.fn(async () => ({ ok: true, models: ['m'], model_found: null }))
    useEngineStore.setState({ client: { putSettings, checkLlm, getLlmStatus: vi.fn(async () => llmStatus()) } as unknown as EngineClient })
    render(<LlmCard />)
    expect(screen.queryByLabelText('API-ключ')).toBeNull()
    fireEvent.click(screen.getByRole('radio', { name: 'Anthropic' }))
    fireEvent.change(screen.getByLabelText('API-ключ'), { target: { value: 'sk-ant-123456789' } })
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }))
    await waitFor(() => expect(secrets.setLlmKey).toHaveBeenCalledWith('sk-ant-123456789'))
    expect(await screen.findByTestId('llm-key-saved')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Проверить' }))
    expect((await screen.findByTestId('llm-check')).textContent).toBe('Ключ работает.')
    await vi.advanceTimersByTimeAsync(500)
    for (const [s] of putSettings.mock.calls) expect(JSON.stringify(s)).not.toContain('sk-ant')
  })

  it('a rejected key is explained in plain language', async () => {
    secrets.status = vi.fn(async () => ({ available: true, llmKey: true }))
    useSettingsStore.setState({ view: { ...view, settings: { ...view.settings, llm_provider: 'anthropic' } } })
    useEngineStore.setState({ client: { getLlmStatus: vi.fn(async () => llmStatus()), checkLlm: vi.fn(async () => { throw new EngineApiError('llm_auth', 'rejected', 400) }) } as unknown as EngineClient })
    render(<LlmCard />)
    await screen.findByTestId('llm-key-saved') // the button is enabled once the saved key is known
    fireEvent.click(screen.getByRole('button', { name: 'Проверить' }))
    expect((await screen.findByTestId('llm-check')).textContent).toMatch(/не принял ключ/)
  })

  it('free local Ollama is the default: offers the download, then the model, then says it is ready', async () => {
    useSettingsStore.setState({ view: { ...view, settings: { ...view.settings, llm_provider: 'auto' } } })
    const getLlmStatus = vi.fn(async () => llmStatus())
    const pullOllamaModel = vi.fn(async () => ({ id: 'p1' }))
    const openExternal = vi.fn(async () => undefined)
    ;(window as unknown as { streamcut: unknown }).streamcut = { secrets, log: vi.fn(), openExternal }
    useEngineStore.setState({ tasks: {}, client: { getLlmStatus, pullOllamaModel } as unknown as EngineClient })
    const { unmount } = render(<LlmCard />)
    fireEvent.click(await screen.findByRole('button', { name: /Скачать Ollama/ }))
    expect(openExternal).toHaveBeenCalledWith('https://ollama.com/download')
    expect(screen.queryByLabelText('API-ключ')).toBeNull() // no key needed for the local model
    unmount()

    getLlmStatus.mockResolvedValue(llmStatus({ running: true, models: ['llama3.1:latest'] }))
    const second = render(<LlmCard />)
    fireEvent.click(await screen.findByRole('button', { name: /Скачать модель/ }))
    await waitFor(() => expect(pullOllamaModel).toHaveBeenCalled())
    second.unmount()

    getLlmStatus.mockResolvedValue(llmStatus({ running: true, models: ['qwen2.5:7b-instruct'], has_model: true }))
    render(<LlmCard />)
    await waitFor(() => expect(screen.getByTestId('ollama-status').textContent).toContain('работает локально и бесплатно'))
  })
})

