import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { EngineApiError, type EngineClient } from '../../api/engineClient'
import { useProjectSync } from '../../hooks/useProjectSync'
import { useEngineStore } from '../../store/engine'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'
import { makeProbe, makeProject, makeTask } from '../../test/fixtures'
import { SourceScreen } from './SourceScreen'

describe('SourceScreen', () => {
  beforeEach(() => {
    useSourceStore.getState().clear()
    useProjectStore.setState({ current: null, recent: [] })
    useEngineStore.setState({ tasks: {}, client: null, connected: false })
  })

  it('shows the recognized-link summary and switches size with quality', () => {
    useSourceStore.setState({ url: 'https://youtu.be/dQw4w9WgXcQ', probe: makeProbe(), qualityId: 'q1' })
    render(<SourceScreen />)
    expect(screen.getByTestId('link-summary').textContent).toBe('Ссылка распознана:YouTube · 46:12 · 1080p60 · 1,4 ГБ')
    expect(screen.getByRole('button', { name: /Скачать 1080p60/ })).toBeTruthy()

    fireEvent.click(screen.getByRole('radio', { name: /720p/ }))
    expect(screen.getByTestId('link-summary').textContent).toContain('720p · ≈500 МБ')
    expect(screen.getByRole('button', { name: /Скачать 720p/ })).toBeTruthy()
    expect(screen.getByText('YouTube', { selector: '[data-active]' })).toBeTruthy()
  })

  it('shows download progress with speed, eta and cancel', () => {
    const cancelTask = vi.fn(async () => makeTask())
    const project = makeProject({ status: 'downloading', task_id: 't1' })
    useEngineStore.setState({
      client: { cancelTask, posterUrl: () => '' } as unknown as EngineClient,
      tasks: {
        t1: makeTask({
          progress: 0.45,
          stage: 'download',
          ref: project.id,
          transfer: { downloaded_bytes: 600 * 1024 ** 2, total_bytes: 1400 * 1024 ** 2, speed_bps: 5 * 1024 ** 2, eta_s: 170 },
        }),
      },
    })
    useProjectStore.setState({ current: project })
    render(<SourceScreen />)
    const panel = screen.getByTestId('task-panel')
    expect(panel.textContent).toContain('Скачивание видео')
    expect(panel.textContent).toContain('45 %')
    expect(panel.textContent).toContain('600 МБ из 1,4 ГБ')
    expect(panel.textContent).toContain('5 МБ/с')
    expect(panel.textContent).toContain('осталось ~3 мин')
    fireEvent.click(screen.getByRole('button', { name: /Отменить/ }))
    expect(cancelTask).toHaveBeenCalledWith('t1')
  })

  it('offers resume for a cancelled download', () => {
    useProjectStore.setState({ current: makeProject({ status: 'cancelled' }) })
    render(<SourceScreen />)
    expect(screen.getByText(/Можно продолжить с того же места/)).toBeTruthy()
    expect(screen.getByRole('button', { name: /Продолжить/ })).toBeTruthy()
  })

  it('lists supported formats in the file drop zone', () => {
    render(<SourceScreen />)
    expect(screen.getByTestId('dropzone').textContent).toContain('MP4 · MOV · MKV · WEBM · AVI · TS · M2TS · FLV')
  })

  it('imports a dropped video and rejects a file without a video extension', async () => {
    const pathForFile = vi.fn()
      .mockReturnValueOnce('C:/test.mp4/mp4')
      .mockReturnValueOnce('C:/test/clip.MP4')
    const project = makeProject({ source: { kind: 'file', file_path: 'C:/test/clip.MP4', fast_mode: false, fast_fallback: false }, status: 'ready' })
    const createProjectFromFile = vi.fn(async () => ({ project, task: makeTask() }))
    useEngineStore.setState({
      client: { createProjectFromFile, listProjects: async () => [] } as unknown as EngineClient,
    })
    vi.stubGlobal('streamcut', { getPathForFile: pathForFile })
    try {
      render(<SourceScreen />)
      const dropzone = screen.getByTestId('dropzone')
      const event = { dataTransfer: { files: [new File([], 'clip.MP4')] } }
      fireEvent.drop(dropzone, event)
      expect(screen.getByRole('alert').textContent).toContain('не поддерживается')
      expect(createProjectFromFile).not.toHaveBeenCalled()
      fireEvent.drop(dropzone, event)
      await waitFor(() => expect(useProjectStore.getState().current).toEqual(project))
      expect(createProjectFromFile).toHaveBeenCalledWith('C:/test/clip.MP4', true)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('opens the latest version of a recent project and reports a missing project', async () => {
    const project = makeProject({ status: 'processing' })
    const ready = { ...project, status: 'ready' as const }
    const getProject = vi.fn()
      .mockResolvedValueOnce(ready)
      .mockRejectedValueOnce(new EngineApiError('project_not_found', 'missing', 404))
    useProjectStore.setState({ recent: [project] })
    useEngineStore.setState({ client: { getProject } as unknown as EngineClient })
    render(<SourceScreen />)

    fireEvent.click(screen.getByRole('button', { name: /Мой стрим/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: /моментам/i })).toBeTruthy())
    expect(getProject).toHaveBeenCalledWith(project.id)
    fireEvent.click(screen.getByRole('button', { name: /Мой стрим/ }))
    expect((await screen.findByRole('alert')).textContent).toContain('Проект не найден')
  })

  it('refreshes the active project when WebSocket reconnects after a missed completion', async () => {
    const project = makeProject({ status: 'processing' })
    const ready = { ...project, status: 'ready' as const }
    const getProject = vi.fn().mockResolvedValueOnce(project).mockResolvedValueOnce(ready)
    useProjectStore.setState({ current: project })
    useEngineStore.setState({ client: { getProject, listProjects: async () => [] } as unknown as EngineClient })
    renderHook(useProjectSync)
    await waitFor(() => expect(getProject).toHaveBeenCalledTimes(1))

    act(() => useEngineStore.getState().setConnected(true))
    await waitFor(() => expect(useProjectStore.getState().current?.status).toBe('ready'))
  })
})
