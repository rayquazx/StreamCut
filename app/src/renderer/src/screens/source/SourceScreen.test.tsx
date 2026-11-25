import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import type { EngineClient } from '../../api/engineClient'
import { useEngineStore } from '../../store/engine'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'
import { makeProbe, makeProject, makeTask } from '../../test/fixtures'
import { SourceScreen } from './SourceScreen'

describe('SourceScreen', () => {
  beforeEach(() => {
    useSourceStore.getState().clear()
    useProjectStore.setState({ current: null, recent: [] })
    useEngineStore.setState({ tasks: {}, client: null })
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
})
