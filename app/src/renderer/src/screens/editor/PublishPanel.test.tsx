import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ClipPosts, PostDraft } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { useEngineStore } from '../../store/engine'
import { parseTags, postText, PublishPanel } from './PublishPanel'

const draft = (over: Partial<PostDraft> = {}): PostDraft =>
  ({ title: '', caption: 'Подпись', hashtags: ['смешное', 'стрим'], edited: false, source: 'rules', ...over })

const lim = (has_title: boolean) => ({ has_title, title_max: has_title ? 100 : 0, caption_max: 2200, hashtags_max: 5 })

const posts = (over: Partial<ClipPosts> = {}): ClipPosts => ({
  moment_id: 'm1', language: 'ru', saved: false, llm_used: false, llm_error: null,
  posts: { tiktok: draft(), shorts: draft({ title: 'Заголовок' }), reels: draft(), youtube: draft({ title: 'Заголовок' }) },
  texts: { tiktok: 'Подпись\n\n#смешное #стрим\n', shorts: '', reels: '', youtube: '' },
  limits: { tiktok: lim(false), shorts: lim(true), reels: lim(false), youtube: lim(true) },
  ...over,
})

describe('PublishPanel', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    ;(window as unknown as { streamcut: unknown }).streamcut = { log: vi.fn(), writeClipboardText: vi.fn(async () => undefined) }
  })
  afterEach(() => vi.useRealTimers())

  it('helpers: hashtags typed as text, the pasted layout', () => {
    expect(parseTags('#a b, ##c  ')).toEqual(['a', 'b', 'c'])
    expect(postText(draft({ title: 'T' }))).toBe('T\n\nПодпись\n\n#смешное #стрим\n')
    expect(postText(draft({ hashtags: [] }))).toBe('Подпись\n')
  })

  it('shows template drafts, asks the model once, saves edits and copies', async () => {
    const generateClipPosts = vi.fn(async () => posts({ saved: true, llm_used: true, posts: { ...posts().posts, tiktok: draft({ caption: 'От модели', source: 'llm' }) } }))
    const putClipPost = vi.fn(async () => posts())
    const client = { getClipPosts: vi.fn(async () => posts()), generateClipPosts, putClipPost } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<PublishPanel projectId="p1" momentId="m1" />)
    await waitFor(() => expect(generateClipPosts).toHaveBeenCalledWith('p1', 'm1', {})) // first open
    expect(await screen.findByDisplayValue('От модели')).toBeTruthy()
    expect(screen.getByText('написано локальной моделью')).toBeTruthy()
    expect(screen.queryByLabelText('Заголовок')).toBeNull() // TikTok has no title

    fireEvent.click(screen.getByRole('tab', { name: 'Shorts' }))
    expect(screen.getByLabelText('Заголовок')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Подпись'), { target: { value: 'Моя подпись' } })
    await act(async () => void vi.advanceTimersByTime(700))
    expect(putClipPost).toHaveBeenCalledWith('p1', 'm1', 'shorts', { title: 'Заголовок', caption: 'Моя подпись', hashtags: ['смешное', 'стрим'] })

    fireEvent.click(screen.getByRole('button', { name: 'Скопировать' }))
    const write = (window as unknown as { streamcut: { writeClipboardText: ReturnType<typeof vi.fn> } }).streamcut.writeClipboardText
    await waitFor(() => expect(write).toHaveBeenCalledWith('Заголовок\n\nМоя подпись\n\n#смешное #стрим\n'))

    fireEvent.click(screen.getByRole('button', { name: 'Сгенерировать заново' }))
    await waitFor(() => expect(generateClipPosts).toHaveBeenLastCalledWith('p1', 'm1', { force: true, platforms: ['shorts'] }))
  })

  it('does not regenerate drafts that were generated before', async () => {
    const generateClipPosts = vi.fn()
    const client = { getClipPosts: vi.fn(async () => posts({ saved: true })), generateClipPosts } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<PublishPanel projectId="p1" momentId="m1" />)
    expect(await screen.findByText('по шаблонам')).toBeTruthy()
    expect(generateClipPosts).not.toHaveBeenCalled()
  })
})
