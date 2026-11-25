import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { useEngineStore } from '../../store/engine'
import { useNavigation } from '../../store/navigation'
import { Sidebar } from './Sidebar'

describe('Sidebar', () => {
  beforeEach(() => {
    useNavigation.setState({ screen: 'source' })
    useEngineStore.setState({ status: null, tasks: {}, client: null, connected: false })
  })

  it('shows the 4 steps in order and navigates on click', () => {
    render(<Sidebar />)
    const steps = within(screen.getByRole('navigation')).getAllByRole('button')
    expect(steps.map((b) => b.textContent)).toEqual(['1Источник', '2Моменты', '3Композиция', '4Экспорт'])
    expect(steps[0]).toHaveProperty('ariaCurrent', 'step')

    fireEvent.click(steps[2])
    expect(useNavigation.getState().screen).toBe('composition')
  })

  it('marks composition step active while in the editor', () => {
    useNavigation.setState({ screen: 'editor' })
    render(<Sidebar />)
    expect(screen.getByRole('button', { name: /Композиция/ }).getAttribute('aria-current')).toBe('step')
  })

  it('shows a friendly error when the engine crashed', () => {
    useEngineStore.setState({
      status: {
        state: 'crashed',
        url: null,
        token: null,
        version: null,
        errorCode: 'python_missing',
        errorDetail: null,
        restarts: 3,
      },
    })
    render(<Sidebar />)
    const panel = screen.getByTestId('engine-status')
    expect(panel.textContent).toContain('Ошибка')
    expect(panel.textContent).toContain('npm run setup')
  })

  it('shows batch progress for active tasks', () => {
    useEngineStore.setState({
      tasks: {
        a: { id: 'a', kind: 'demo', status: 'running', progress: 0.5, message: '', error: null, created_at: 1 },
      },
    })
    render(<Sidebar />)
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('50')
  })
})
