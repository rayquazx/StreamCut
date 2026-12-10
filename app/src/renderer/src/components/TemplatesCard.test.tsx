import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { LookTemplate, TemplateApplied } from '@streamcut/shared'
import type { EngineClient } from '../api/engineClient'
import { useCompositionStore } from '../store/composition'
import { useEditorStore } from '../store/editor'
import { useEngineStore } from '../store/engine'
import { useTemplatesStore } from '../store/templates'
import { TemplatesCard } from './TemplatesCard'

const tpl = (over: Partial<LookTemplate> = {}): LookTemplate => ({
  id: 'look-1', name: 'Мой стиль', created_at: 1, parts: ['layout', 'subtitles'], batch: {}, clip: {}, edit: {}, assets: {},
  has_thumb: false, ...over,
})

const applied = (over: Partial<TemplateApplied> = {}): TemplateApplied => ({
  template_id: 'look-1', clips: 1, skipped: ['format'], undo: { composition: {} as never, clip_compositions: {}, clip_edits: {} }, ...over,
})

describe('TemplatesCard', () => {
  beforeEach(() => {
    useTemplatesStore.setState({ items: [], loaded: false, busy: false, last: null })
    useCompositionStore.setState({ projectId: null, momentId: null })
    useEditorStore.setState({ projectId: null, momentId: null })
    ;(window as unknown as { streamcut: unknown }).streamcut = { log: vi.fn() }
  })

  it('saves the clip look with the chosen parts', async () => {
    const createTemplate = vi.fn(async () => tpl({ id: 'new', name: 'TikTok', parts: ['layout', 'subtitles', 'overlays'] }))
    useEngineStore.setState({ client: { listTemplates: vi.fn(async () => []), createTemplate } as unknown as EngineClient })
    render(<TemplatesCard projectId="p1" momentId="m1" />)
    expect(await screen.findByText(/Шаблонов пока нет/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить как шаблон' }))
    fireEvent.change(screen.getByLabelText('Название шаблона'), { target: { value: 'TikTok' } })
    fireEvent.click(within(screen.getByRole('group', { name: 'Что сохранить' })).getByRole('checkbox', { name: 'Музыка' }))
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }))
    await waitFor(() => expect(createTemplate).toHaveBeenCalledWith({ project_id: 'p1', moment_id: 'm1', name: 'TikTok', parts: ['layout', 'subtitles', 'overlays'] }))
    expect(await screen.findByText('TikTok')).toBeTruthy()
  })

  it('applies to the clip or the batch, then undoes', async () => {
    const applyTemplate = vi.fn(async () => applied())
    const restoreTemplate = vi.fn(async () => '')
    const deleteTemplate = vi.fn(async () => [])
    useEngineStore.setState({
      client: { listTemplates: vi.fn(async () => [tpl()]), applyTemplate, restoreTemplate, deleteTemplate } as unknown as EngineClient,
    })
    render(<TemplatesCard projectId="p1" momentId="m1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'К этому клипу' }))
    await waitFor(() => expect(applyTemplate).toHaveBeenCalledWith('p1', 'look-1', 'clip', 'm1'))
    const bar = await screen.findByTestId('template-applied')
    expect(bar.textContent).toContain('«Мой стиль» применён к 1 клипу')
    expect(bar.textContent).toContain('общие для пачки')
    fireEvent.click(within(bar).getByRole('button', { name: /Отменить/ }))
    await waitFor(() => expect(restoreTemplate).toHaveBeenCalledWith('p1', applied().undo))
    await waitFor(() => expect(screen.queryByTestId('template-applied')).toBeNull())

    fireEvent.click(screen.getByRole('button', { name: 'Ко всем отобранным' }))
    await waitFor(() => expect(applyTemplate).toHaveBeenLastCalledWith('p1', 'look-1', 'selected', undefined))
    fireEvent.click(screen.getByRole('button', { name: 'Удалить шаблон «Мой стиль»' }))
    await waitFor(() => expect(deleteTemplate).toHaveBeenCalledWith('look-1'))
  })
})
