import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { useProjectStore } from '../../store/project'
import { makeProject } from '../../test/fixtures'
import { PerfPanel } from './PerfPanel'

describe('PerfPanel', () => {
  it('renders nothing without stats', () => {
    useProjectStore.setState({ current: makeProject({ analysis: { status: 'done', model: 'small', timings: {} } }) })
    const { container } = render(<PerfPanel />)
    expect(container.textContent).toBe('')
  })

  it('shows time, device and speed per step of the last run', () => {
    const perf = {
      media_s: 3600, total_s: 300, peak_rss_mb: 812.4, model: 'small', batch_size: 16,
      steps: {
        transcribe: { seconds: 240, device: 'cuda', rtf: 15 },
        audio: { seconds: 40.5, device: 'cpu', rtf: 88.9 },
        classify: { seconds: 12, device: 'llm:qwen2.5:7b', rtf: 300 },
      },
    }
    useProjectStore.setState({ current: makeProject({ analysis: { status: 'done', model: 'small', timings: {}, perf } }) })
    render(<PerfPanel />)
    const panel = screen.getByTestId('perf-panel')
    expect(panel.textContent).toContain('5:00 · ×12.0')
    expect(panel.textContent).toContain('батч 16')
    expect(panel.textContent).toContain('пик памяти 812 МБ')
    expect(screen.getByTestId('perf-transcribe').textContent).toContain('4:00')
    expect(screen.getByTestId('perf-transcribe').textContent).toContain('GPU')
    expect(screen.getByTestId('perf-audio').textContent).toContain('40.5 с')
    expect(screen.getByTestId('perf-classify').textContent).toContain('qwen2.5:7b')
  })
})
