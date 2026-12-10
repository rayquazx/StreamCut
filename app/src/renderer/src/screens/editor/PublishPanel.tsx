// «Публикация»: title, caption and hashtags for each platform, in the clip's language.
// Template drafts arrive at once; with a local model (Ollama) they are rewritten in the background
// the first time the clip is opened. The user's edits are saved (debounced) and survive regeneration.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Copy, Loader2, Sparkles } from 'lucide-react'
import type { ClipPosts, PostDraft } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { copyText } from '../../lib/clipboard'
import { notifyError } from '../../lib/notify'
import { useEngineStore } from '../../store/engine'

export const POST_PLATFORMS = ['tiktok', 'shorts', 'reels', 'youtube'] as const
export type PostPlatform = (typeof POST_PLATFORMS)[number]
const SAVE_DELAY_MS = 600

/** Hashtags typed as text: «#a b, #c» -> ['a', 'b', 'c']. */
export function parseTags(text: string): string[] {
  return text.split(/[\s,]+/).map((t) => t.replace(/^#+/, '').trim()).filter(Boolean)
}

/** What gets pasted: title, caption, hashtags (the same layout as the engine's .txt). */
export function postText(d: PostDraft): string {
  return [d.title.trim(), d.caption.trim(), (d.hashtags ?? []).filter(Boolean).map((t) => `#${t}`).join(' ')].filter(Boolean).join('\n\n') + '\n'
}

export function PublishPanel({ projectId, momentId }: { projectId: string; momentId: string }) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const [posts, setPosts] = useState<ClipPosts | null>(null)
  const [platform, setPlatform] = useState<PostPlatform>('tiktok')
  const [generating, setGenerating] = useState(false)
  const [tagsText, setTagsText] = useState('')
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const key = `${projectId}/${momentId}`
  const current = useRef(key)
  current.current = key
  const k = (name: string, o: Record<string, string | number> = {}) => t(`editor.publish.${name}`, o)

  const generate = useCallback(async (force = false) => {
    if (!client) return
    const mine = key
    setGenerating(true)
    try {
      const res = await client.generateClipPosts(projectId, momentId, force ? { force: true, platforms: [platform] } : {})
      if (current.current === mine) setPosts(res)
    } catch (err) {
      notifyError(err, 'editor.posts')
    } finally {
      if (current.current === mine) setGenerating(false)
    }
  }, [client, projectId, momentId, key, platform])

  useEffect(() => {
    if (!client) return
    let alive = true
    setPosts(null)
    // a failing panel must never take the editor down: errors become a toast
    Promise.resolve().then(() => client.getClipPosts(projectId, momentId)).then((res) => {
      if (!alive) return
      setPosts(res)
      // first open: let the local model rewrite the template drafts (templates if there is none)
      if (!res.saved) void generate()
    }).catch((err) => notifyError(err, 'editor.posts', { once: 'editor.posts' }))
    return () => {
      alive = false
    }
  }, [client, projectId, momentId]) // eslint-disable-line react-hooks/exhaustive-deps

  const draft = posts?.posts[platform]
  useEffect(() => {
    setTagsText((draft?.hashtags ?? []).map((x) => `#${x}`).join(' '))
  }, [(draft?.hashtags ?? []).join(' '), platform]) // eslint-disable-line react-hooks/exhaustive-deps

  const edit = (patch: Partial<PostDraft>) => {
    if (!posts || !draft || !client) return
    const next: PostDraft = { ...draft, ...patch, edited: true }
    setPosts({ ...posts, posts: { ...posts.posts, [platform]: next } })
    if (timer.current) clearTimeout(timer.current)
    const target = platform
    timer.current = setTimeout(() => {
      client.putClipPost(projectId, momentId, target, { title: next.title, caption: next.caption, hashtags: next.hashtags })
        .catch((err) => notifyError(err, 'editor.posts'))
    }, SAVE_DELAY_MS)
  }

  if (!posts || !draft) {
    return <Card className="p-4"><CardTitle>{k('title')}</CardTitle><Loader2 className="size-4 animate-spin text-muted" aria-hidden /></Card>
  }
  const lim = posts.limits[platform]
  return (
    <Card className="flex flex-col gap-3 p-4" data-testid="publish-panel">
      <CardTitle aside={
        <span className="text-[11px] text-subtle">{posts.llm_used ? k('byModel') : k('byTemplates')}</span>
      }>{k('title')}</CardTitle>
      <div role="tablist" aria-label={k('title')} className="flex flex-wrap gap-1 rounded-ctl border border-border bg-bg p-1">
        {POST_PLATFORMS.map((p) => (
          <button key={p} type="button" role="tab" aria-selected={platform === p} onClick={() => setPlatform(p)}
            className={cn('rounded-lg px-2.5 py-1 text-xs', platform === p ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
            {k(`platform.${p}`)}
          </button>
        ))}
      </div>
      {lim.has_title && (
        <label className="flex flex-col gap-1">
          <span className="flex justify-between text-xs text-muted">{k('videoTitle')}
            <span className={cn('num', draft.title.length > lim.title_max && 'text-danger')}>{draft.title.length}/{lim.title_max}</span>
          </span>
          <input value={draft.title} aria-label={k('videoTitle')} onChange={(e) => edit({ title: e.target.value })}
            className="rounded-lg border border-border bg-bg px-2 py-1.5 text-sm select-text" />
        </label>
      )}
      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-xs text-muted">{k('caption')}
          <span className={cn('num', draft.caption.length > lim.caption_max && 'text-danger')}>{draft.caption.length}/{lim.caption_max}</span>
        </span>
        <textarea value={draft.caption} aria-label={k('caption')} rows={3} onChange={(e) => edit({ caption: e.target.value })}
          className="resize-y rounded-lg border border-border bg-bg px-2 py-1.5 text-sm select-text" />
      </label>
      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-xs text-muted">{k('hashtags')}
          <span className={cn('num', (draft.hashtags ?? []).length > lim.hashtags_max && 'text-warning')}>{(draft.hashtags ?? []).length}/{lim.hashtags_max}</span>
        </span>
        <input value={tagsText} aria-label={k('hashtags')} onChange={(e) => setTagsText(e.target.value)}
          onBlur={() => edit({ hashtags: parseTags(tagsText) })}
          className="rounded-lg border border-border bg-bg px-2 py-1.5 text-sm select-text" />
      </label>
      {posts.llm_error && posts.llm_error !== 'llm_unavailable' && <p className="text-[11px] text-warning">{k('modelFailed')}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" onClick={() => void copyText(postText(draft), 'editor.posts')}>
          <Copy className="size-3.5" aria-hidden />{k('copy')}
        </Button>
        <Button size="sm" variant="secondary" disabled={generating} onClick={() => void generate(true)}>
          {generating ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <Sparkles className="size-3.5" aria-hidden />}
          {k('regenerate')}
        </Button>
      </div>
      <span className="text-[11px] text-subtle">{k('hint')}</span>
    </Card>
  )
}
