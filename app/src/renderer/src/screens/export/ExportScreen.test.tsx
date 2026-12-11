import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ExportPreset, ExportState, SettingsView, SystemSnapshot } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { SystemWidget, metricValues } from '../../components/header/SystemWidget'
import i18n from '../../i18n'
import { useEngineStore } from '../../store/engine'
import { SAVE_DELAY_MS, applyPatch, liveJobs, useExportStore } from '../../store/export'
import { useProjectStore } from '../../store/project'
import { useSettingsStore } from '../../store/settings'
import { makeProject, makeTask } from '../../test/fixtures'
import { LanguageCard, LimitsCard } from '../SettingsCards'
import { ExportScreen } from './ExportScreen'

const PRESETS: ExportPreset[] = [
  { id: 'tiktok', name: 'TikTok', container: 'mp4', codec: 'h264', resolution: '1080p', fps: 30, max_duration_s: 600, note: '' },
  { id: 'shorts', name: 'YouTube Shorts', container: 'mp4', codec: 'h264', resolution: '1080p', fps: 60, max_duration_s: 180, note: '' },
]

function state(patch: Partial<ExportState> = {}): ExportState {
  return {
    project_id: 'Мой стрим', output_dir: 'C:/Videos/StreamCut/клипы/Мой_стрим', task_id: null, running: false, paused: false, interrupted: false,
    settings: { preset: 'tiktok', container: 'mp4', codec: 'h264', resolution: '1080p', fps: 30, quality: 'high', loudnorm: true, name_template: '{номер}_{тема}', output_dir: null, srt: false, captions: true, targets: [] },
    jobs: [
      { moment_id: 'funny-1', key: 'funny-1', index: 1, title: '«Бужи, бля, Let\'s go!»', duration: 16, status: 'queued', progress: 0, eta_s: null, file: null, size_bytes: null, encoder: null, fell_back: false, loudness_lufs: null, error: null, error_code: null, too_long: false },
      { moment_id: 'rage-2', key: 'rage-2', index: 2, title: '«Второй»', duration: 200, status: 'queued', progress: 0, eta_s: null, file: null, size_bytes: null, encoder: null, fell_back: false, loudness_lufs: null, error: null, error_code: null, too_long: true },
    ],
    ...patch,
  }
}

describe('export store logic', () => {
  it('a preset fills its fields; editing a field makes the settings custom', () => {
    const s = state().settings
    expect(applyPatch(s, { preset: 'shorts' }, PRESETS)).toMatchObject({ preset: 'shorts', fps: 60 })
    expect(applyPatch(s, { fps: 60 }, PRESETS)).toMatchObject({ preset: 'custom', fps: 60 })
    expect(applyPatch(s, { loudnorm: false }, PRESETS).preset).toBe('tiktok') // not a preset field
    expect(applyPatch(s, { srt: true }, PRESETS).preset).toBe('tiktok') // .srt never makes the settings custom
    expect(applyPatch({ ...s, container: 'mov', codec: 'prores' }, { container: 'mp4' }, PRESETS).codec).toBe('h264')
  })

  it('merges live per-clip progress from the running task', () => {
    const task = makeTask({ id: 'e1', kind: 'export', status: 'running', items: [
      { id: 'funny-1', status: 'running', progress: 0.4, eta_s: 3, detail: 'NVENC' },
      { id: 'rage-2', status: 'queued', progress: 0, eta_s: null, detail: null },
    ] })
    const jobs = liveJobs(state({ task_id: 'e1' }), task)
    expect(jobs[0]).toMatchObject({ status: 'running', progress: 0.4, encoder: 'NVENC' })
  })
})

describe('ExportScreen', () => {
  let startExport: ReturnType<typeof vi.fn>
  let putExportSettings: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    startExport = vi.fn(async () => state({ task_id: 'e1', running: true }))
    putExportSettings = vi.fn(async (_id: string, s: ExportState['settings']) => s)
    useProjectStore.setState({ current: makeProject({ status: 'ready' }) })
    useExportStore.setState({ projectId: null, state: null, presets: [], error: null })
    useEngineStore.setState({
      tasks: {}, system: null,
      client: {
        getExportState: vi.fn(async () => state()), listExportPresets: vi.fn(async () => PRESETS), startExport, putExportSettings,
        momentThumbUrl: () => 'http://x/thumb.jpg', cancelExportClip: vi.fn(async () => state()), cancelTask: vi.fn(),
      } as unknown as EngineClient,
    })
  })
  afterEach(() => vi.useRealTimers())

  it('shows the queue, the file name example and the platform warning; starts the batch', async () => {
    render(<ExportScreen />)
    await waitFor(() => expect(screen.getAllByTestId('export-job')).toHaveLength(2))
    expect(screen.getByTestId('name-example').textContent).toContain('01_Бужи_бля_Lets_go.mp4')
    expect(screen.getAllByTestId('export-job')[1].textContent).toContain('Длиннее, чем разрешает площадка')
    expect(screen.getByTestId('export-summary').textContent).toContain('ещё 2 клипа')
    fireEvent.click(screen.getByRole('button', { name: /Экспортировать 2 клипа/ }))
    await waitFor(() => expect(startExport).toHaveBeenCalledWith('Мой стрим'))
  })

  it('saves settings with a delay and updates the example for webm', async () => {
    render(<ExportScreen />)
    await waitFor(() => expect(screen.getByTestId('name-example')).toBeTruthy())
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Формат' })).getByRole('radio', { name: 'WebM' }))
    expect(screen.getByTestId('name-example').textContent).toContain('.webm')
    fireEvent.click(screen.getByRole('checkbox', { name: /Субтитры \.srt/ }))
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
    await waitFor(() => expect(putExportSettings).toHaveBeenCalledTimes(1))
    expect(putExportSettings.mock.calls[0][1]).toMatchObject({ container: 'webm', preset: 'custom', srt: true })
  })

  it('several platforms, trim to the limit and «export all approved»', async () => {
    const fitClipToLimit = vi.fn(async () => state())
    const summary = { clips: 5, pending: 3, projects: [
      { project_id: 'Мой стрим', name: 'Мой стрим', clips: 2, pending: 2, status: 'pending' as const },
      { project_id: 'other', name: 'Другой', clips: 3, pending: 1, status: 'pending' as const },
    ] }
    const exportAllApproved = vi.fn(async () => ({ ...summary, projects: summary.projects.map((p) => ({ ...p, status: 'started' as const })) }))
    useEngineStore.setState({ client: { ...useEngineStore.getState().client!, fitClipToLimit, exportAllApproved,
      approvedClips: vi.fn(async () => summary),
      getExportState: vi.fn(async () => state({ jobs: [state().jobs[0], { ...state().jobs[1], max_duration_s: 180 }] })) } as EngineClient })
    render(<ExportScreen />)
    await waitFor(() => expect(screen.getAllByTestId('export-job')).toHaveLength(2))

    fireEvent.click(screen.getByRole('button', { name: /Обрезать до 3:00/ }))
    await waitFor(() => expect(fitClipToLimit).toHaveBeenCalledWith('Мой стрим', 'rage-2', 180))

    const group = screen.getByRole('group', { name: 'Сразу в несколько площадок' })
    fireEvent.click(within(group).getByRole('checkbox', { name: 'TikTok' }))
    fireEvent.click(within(group).getByRole('checkbox', { name: 'YouTube Shorts' }))
    expect(group.textContent).toContain('По файлу на 2 площадки')
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
    await waitFor(() => expect(putExportSettings).toHaveBeenCalled())
    expect(putExportSettings.mock.calls.at(-1)![1]).toMatchObject({ targets: ['tiktok', 'shorts'], preset: 'tiktok' })

    const all = await screen.findByTestId('export-all')
    expect(all.textContent).toContain('5 одобренных клипов · в 2 проектах · не экспортировано 3 файла')
    fireEvent.click(within(all).getByRole('button', { name: 'Экспортировать все одобренные' }))
    await waitFor(() => expect(exportAllApproved).toHaveBeenCalled())
  })

  it('an export cut off by closing the app offers to continue only the rest', async () => {
    const resumeExport = vi.fn(async () => state({ task_id: 'e2', running: true }))
    const done = { ...state().jobs[0], status: 'done' as const, file: 'C:/x/01_a.mp4', progress: 1 }
    useEngineStore.setState({ client: { ...useEngineStore.getState().client!, resumeExport,
      getExportState: vi.fn(async () => state({ interrupted: true, jobs: [done, state().jobs[1]] })) } as EngineClient })
    render(<ExportScreen />)
    const banner = await screen.findByTestId('export-interrupted')
    fireEvent.click(within(banner).getByRole('button', { name: /Продолжить экспорт/ }))
    await waitFor(() => expect(resumeExport).toHaveBeenCalledWith('Мой стрим'))
  })

  it('live progress, cancel per clip while running', async () => {
    useEngineStore.setState({ tasks: { e1: makeTask({ id: 'e1', kind: 'export', status: 'running', progress: 0.2, ref: 'Мой стрим', items: [
      { id: 'funny-1', status: 'running', progress: 0.5, eta_s: 4, detail: 'NVENC' },
      { id: 'rage-2', status: 'queued', progress: 0, eta_s: null, detail: null },
    ] }) } })
    useEngineStore.setState({ client: { ...useEngineStore.getState().client!, getExportState: vi.fn(async () => state({ task_id: 'e1', running: true })) } as EngineClient })
    render(<ExportScreen />)
    await waitFor(() => expect(screen.getAllByTestId('export-job')[0].textContent).toContain('NVENC'))
    expect(screen.getByRole('button', { name: /Отменить всё/ })).toBeTruthy()
    fireEvent.click(within(screen.getAllByTestId('export-job')[1]).getByRole('button', { name: 'Отменить' }))
    await waitFor(() => expect(useEngineStore.getState().client!.cancelExportClip).toHaveBeenCalledWith('Мой стрим', 'rage-2'))
  })
})

const SNAP: SystemSnapshot = {
  cpu_percent: 93, ram_used_bytes: 12 * 2 ** 30, ram_total_bytes: 32 * 2 ** 30,
  disks: [{ path: 'C:/Videos', free_bytes: 200 * 2 ** 30, total_bytes: 1000 * 2 ** 30 }],
  gpu: { name: 'RTX', util_percent: 75, temp_c: 61, mem_used_bytes: null, mem_total_bytes: null },
  processes: [{ pid: 2, name: 'ffmpeg.exe', label: 'export', cpu_percent: 40.5, rss_bytes: 300 * 2 ** 20, task_id: null }],
  app_cpu_percent: 45, app_rss_bytes: 900 * 2 ** 20, paused: false, waiting_for_memory: false,
  cpu_temp_c: null, cpu_peak_5m: 97, ram_peak_5m: 40, gpu_peak_5m: 80, sampler_cpu_percent: 0.03, taken_at: 1,
}

describe('SystemWidget', () => {
  it('shows live metrics with thresholds, who uses resources, and pauses processing', async () => {
    const pauseProcessing = vi.fn(async () => ({ paused: true }))
    useEngineStore.setState({ system: SNAP, client: { pauseProcessing } as unknown as EngineClient })
    const v = metricValues(SNAP, 'ru')
    expect(v.cpu.text).toBe('93%')
    expect(v.ram.text).toBe('38%')
    render(<SystemWidget />)
    expect(screen.getByTestId('system-metrics').textContent).toContain('93%')
    fireEvent.click(screen.getByTestId('system-metrics'))
    expect(screen.getByTestId('system-popover').textContent).toContain('Экспорт')
    expect(screen.getByTestId('system-details').textContent).toContain('61 °C')
    expect(screen.getByTestId('system-details').textContent).toContain('пик 5 мин: 97%')
    fireEvent.click(screen.getByRole('button', { name: 'Приостановить обработку' }))
    await waitFor(() => expect(pauseProcessing).toHaveBeenCalled())
    expect(screen.getByTestId('paused-badge')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Закрыть' }))
    expect(screen.queryByTestId('system-popover')).toBeNull()
  })
})

describe('Settings', () => {
  const view: SettingsView = {
    settings: { language: 'ru', speech_language: 'auto', whisper_model: 'small', projects_dir: null, cache_dir: null, export_dir: null, encoder: 'auto', gpu: 'auto', cpu_limit: 100, ram_limit_gb: null, priority: 'normal', parallel_exports: 1, max_parallel_downloads: 2, max_parallel_analyses: 1, check_updates: true, update_channel: 'beta', background_render: true, close_to_tray: false, watch_interval_min: 60, ai_device: 'auto', llm_provider: 'off', llm_base_url: null, llm_model: null, ollama_url: 'http://127.0.0.1:11434', ollama_model: 'qwen2.5:7b-instruct', setup_completed: true },
    projects_dir: 'C:/p', export_dir: 'C:/e', cache_dir: null, cpu_count: 16, ram_total_gb: 31.6, threads: 16,
  }

  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
  afterEach(async () => {
    vi.useRealTimers()
    await i18n.changeLanguage('ru')
  })

  it('carries the old localStorage model over once, applies the language on the fly', async () => {
    localStorage.setItem('streamcut.settings', JSON.stringify({ whisperModel: 'medium' }))
    const putSettings = vi.fn(async (s: SettingsView['settings']) => ({ ...view, settings: s }))
    useEngineStore.setState({ client: { getSettings: vi.fn(async () => view), putSettings, listModels: vi.fn(async () => []) } as unknown as EngineClient })
    await useSettingsStore.getState().load()
    expect(putSettings).toHaveBeenCalledWith(expect.objectContaining({ whisper_model: 'medium' }))
    expect(localStorage.getItem('streamcut.settings')).toBeNull()
    expect(useSettingsStore.getState().whisperModel).toBe('medium')
    render(<><LanguageCard /><LimitsCard /></>)
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Язык интерфейса' })).getByRole('radio', { name: 'English' }))
    expect(i18n.language).toBe('en')
    expect(screen.getByText('CPU limit')).toBeTruthy()
    fireEvent.change(screen.getByRole('slider', { name: 'CPU limit' }), { target: { value: '4' } }) // 4 of 16 cores = 25 %
    expect(screen.getByText(/4 of 16 cores/)).toBeTruthy()
    fireEvent.click(screen.getByRole('switch', { name: 'Do not disturb other apps' }))
    await act(async () => void vi.advanceTimersByTime(500))
    await waitFor(() => expect(putSettings).toHaveBeenLastCalledWith(expect.objectContaining({ language: 'en', cpu_limit: 25, priority: 'low' })))
  })
})
