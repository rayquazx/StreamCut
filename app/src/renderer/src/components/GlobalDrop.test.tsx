import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import type { EngineClient } from '../api/engineClient'
import { useHotkeys } from '../hooks/useHotkeys'
import { useEngineStore } from '../store/engine'
import { useNavigation } from '../store/navigation'
import { useNotifications } from '../store/notifications'
import { useProjectStore } from '../store/project'
import { useSourceStore } from '../store/source'
import { GlobalDrop, splitDropped } from './GlobalDrop'

function dropEvent(type: string, files: { name: string }[], prevented = false) {
  const e = new Event(type, { bubbles: true, cancelable: true }) as DragEvent
  Object.defineProperty(e, 'dataTransfer', { value: { types: ['Files'], files } })
  if (prevented) e.preventDefault()
  return e
}

describe('GlobalDrop', () => {
  beforeEach(() => {
    useNotifications.setState({ toasts: [] })
    useNavigation.setState({ screen: 'library' })
    useProjectStore.setState({ current: null, recent: [] })
    useSourceStore.setState({ starting: false, startError: null })
    ;(window as unknown as { streamcut: unknown }).streamcut = {
      log: vi.fn(),
      getPathForFile: (f: { name: string }) => `C:/v/${f.name}`,
    }
  })

  it('splits video files from the rest', () => {
    expect(splitDropped(['a.MP4', 'b.mkv', 'c.txt', 'noext'])).toEqual({ videos: ['a.MP4', 'b.mkv'], rejected: ['c.txt', 'noext'] })
  })

  it('shows the overlay while files are dragged and imports every video dropped anywhere', async () => {
    let n = 0
    const createProjectFromFile = vi.fn(async (path: string) => {
      n += 1
      return { project: { id: `p${n}`, name: path }, task: { id: `t${n}`, kind: 'import', status: 'queued', progress: 0, created_at: 1 } }
    })
    useEngineStore.setState({ tasks: {}, client: { createProjectFromFile, listProjects: vi.fn(async () => []) } as unknown as EngineClient })
    render(<GlobalDrop />)
    act(() => {
      window.dispatchEvent(dropEvent('dragenter', []))
    })
    expect(screen.getByTestId('global-drop')).toBeTruthy()
    act(() => {
      window.dispatchEvent(dropEvent('drop', [{ name: 'one.mp4' }, { name: 'two.mkv' }, { name: 'notes.txt' }]))
    })
    expect(screen.queryByTestId('global-drop')).toBeNull()
    await waitFor(() => expect(createProjectFromFile).toHaveBeenCalledTimes(2))
    expect(createProjectFromFile.mock.calls.map((c) => c[0])).toEqual(['C:/v/one.mp4', 'C:/v/two.mkv'])
    expect(useNavigation.getState().screen).toBe('source')
    await waitFor(() => expect(useProjectStore.getState().current?.id).toBe('p1')) // the first one is opened
    const texts = useNotifications.getState().toasts.map((x) => x.text)
    expect(texts.some((x) => x.includes('.txt'))).toBe(true) // the rejected file is named
    await waitFor(() => expect(useNotifications.getState().toasts.map((x) => x.text)).toContain('Импортируются 2 файла'))
    expect(Object.keys(useEngineStore.getState().tasks)).toEqual(['t1', 't2'])
  })

  it('leaves drops handled by a drop zone of its own alone', () => {
    const createProjectFromFile = vi.fn()
    useEngineStore.setState({ client: { createProjectFromFile } as unknown as EngineClient })
    render(<GlobalDrop />)
    act(() => {
      window.dispatchEvent(dropEvent('drop', [{ name: 'one.mp4' }], true))
    })
    expect(createProjectFromFile).not.toHaveBeenCalled()
    expect(useNavigation.getState().screen).toBe('library')
  })
})

describe('useHotkeys', () => {
  it('runs bindings by key code, Mod+ and releases; ignores typing and Alt', () => {
    const space = vi.fn()
    const undo = vi.fn()
    const upK = vi.fn()
    const passthrough = vi.fn(() => false as const)
    renderHook(() => useHotkeys({ Space: space, 'Mod+KeyZ': undo, 'up:KeyK': upK, Enter: passthrough }))
    const space1 = new KeyboardEvent('keydown', { code: 'Space', cancelable: true })
    window.dispatchEvent(space1)
    expect(space).toHaveBeenCalledTimes(1)
    expect(space1.defaultPrevented).toBe(true)
    window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyZ', ctrlKey: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyZ' })) // plain Z is not bound
    expect(undo).toHaveBeenCalledTimes(1)
    window.dispatchEvent(new KeyboardEvent('keyup', { code: 'KeyK' }))
    expect(upK).toHaveBeenCalledTimes(1)
    const enter = new KeyboardEvent('keydown', { code: 'Enter', cancelable: true })
    window.dispatchEvent(enter)
    expect(passthrough).toHaveBeenCalled()
    expect(enter.defaultPrevented).toBe(false)
    window.dispatchEvent(new KeyboardEvent('keydown', { code: 'Space', altKey: true }))
    const input = document.createElement('input')
    document.body.appendChild(input)
    fireEvent.keyDown(input, { code: 'Space' })
    expect(space).toHaveBeenCalledTimes(1)
    input.remove()
  })
})
