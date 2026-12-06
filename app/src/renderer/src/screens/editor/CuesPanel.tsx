import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Combine, Plus, Scissors, Trash2 } from 'lucide-react'
import type { Cue, EmojiInfo } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { cueText, mergeCues, newCue, setCueText, splitCue, toggleAccent, toOut, toSrc } from '../../lib/editor'
import { docSegments, useEditorStore } from '../../store/editor'
import { useEngineStore } from '../../store/engine'
import { logWarn } from '../../lib/notify'
import { fmt } from './Player'

const AUTO = '__auto'

export function CuesPanel({ seek }: { seek: (t: number) => void }) {
  const { t } = useTranslation()
  const { view, doc, selection, select, setCues, apply, t: now } = useEditorStore()
  const listRef = useRef<HTMLDivElement>(null)
  const client = useEngineStore((s) => s.client)
  const [emojiChoices, setEmojiChoices] = useState<EmojiInfo[]>([])
  const emojiOn = Boolean(doc?.edit.emoji_auto)
  useEffect(() => {
    if (!client || !emojiOn || emojiChoices.length) return
    client.listEmoji().then(setEmojiChoices, (err: unknown) => logWarn('editor.emoji', 'emoji list failed', err))
  }, [client, emojiOn, emojiChoices.length])
  const selectedId = selection?.kind === 'cue' ? selection.id : null
  useEffect(() => {
    if (!selectedId) return
    listRef.current?.querySelector(`[data-cue="${CSS.escape(selectedId)}"]`)?.scrollIntoView?.({ block: 'nearest' })
  }, [selectedId])
  if (!view || !doc) return null
  const segs = docSegments(doc)
  const cues: Cue[] = [...(doc.edit.cues ?? view.cues)].sort((a, b) => a.start - b.start)
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`editor.cues.${key}`, opts)
  const update = (id: string, fn: (c: Cue) => Cue | Cue[] | null, key?: string) =>
    setCues((list) => list.flatMap((c) => (c.id === id ? (fn(c) ?? []) : [c])), key)

  return (
    <Card className="flex min-h-0 flex-col gap-3 p-4">
      <CardTitle aside={
        <Button size="sm" variant="ghost" onClick={() => {
          const cue = newCue(toSrc(segs, now), k('newText'))
          setCues((list) => [...list, cue])
          select({ kind: 'cue', id: cue.id })
        }}>
          <Plus className="size-3.5" aria-hidden />
          {k('add')}
        </Button>
      }>
        {k('title', { count: cues.length })}
      </CardTitle>
      {view.hook_enabled && (
        <label className="flex flex-col gap-1 text-[11px] text-subtle">
          {k('hook')}
          <input type="text" maxLength={120} value={doc.edit.hook_text ?? ''} placeholder={view.hook_title} data-testid="hook-text"
            onChange={(e) => {
              const value = e.target.value
              apply((d) => ({ ...d, edit: { ...d.edit, hook_text: value.trim() ? value : null } }), 'hook-text')
            }}
            className="rounded-lg border border-border bg-bg px-2 py-1.5 text-sm text-fg" />
        </label>
      )}
      <label className="flex items-center gap-2 text-xs text-muted" title={k('emojiHint')}>
        <input type="checkbox" checked={emojiOn} data-testid="emoji-auto"
          onChange={(e) => {
            const on = e.target.checked
            apply((d) => ({ ...d, edit: { ...d.edit, emoji_auto: on } }))
          }} />
        {k('emojiAuto')}
      </label>
      {!view.has_transcript && <p className="text-xs text-subtle">{k('noTranscript')}</p>}
      <div ref={listRef} className="flex max-h-[520px] flex-col gap-2 overflow-y-auto pr-1" data-testid="cues-list">
        {cues.map((cue, i) => {
          const active = cue.id === selectedId
          const visible = toOut(segs, cue.end) > toOut(segs, cue.start)
          return (
            <div key={cue.id} data-cue={cue.id}
              className={cn('rounded-xl border p-2 transition', active ? 'border-accent bg-surface-2' : 'border-border', !visible && 'opacity-40')}>
              <div className="mb-1 flex items-center gap-2">
                <button type="button" className="num text-[11px] text-subtle hover:text-fg"
                  onClick={() => { select({ kind: 'cue', id: cue.id }); seek(toOut(segs, cue.start)) }}>
                  {fmt(toOut(segs, cue.start))}
                </button>
                {emojiOn && (
                  <select aria-label={k('emoji', { n: i + 1 })} value={cue.emoji == null ? AUTO : cue.emoji}
                    onChange={(e) => {
                      const v = e.target.value
                      update(cue.id, (c) => ({ ...c, emoji: v === AUTO ? null : v }))
                    }}
                    className="rounded-md border border-border bg-bg px-1 py-0.5 text-xs">
                    <option value={AUTO}>{k('emojiAutoOne')}</option>
                    <option value="">{k('emojiNone')}</option>
                    {cue.emoji && !emojiChoices.some((x) => x.emoji === cue.emoji) && <option value={cue.emoji}>{cue.emoji}</option>}
                    {emojiChoices.map((x) => <option key={x.file} value={x.emoji}>{x.emoji}</option>)}
                  </select>
                )}
                <div className="ml-auto flex gap-0.5">
                  <Button size="sm" variant="ghost" className="h-6 px-1.5" aria-label={k('merge')} title={k('merge')}
                    disabled={i >= cues.length - 1}
                    onClick={() => setCues((list) => {
                      const next = cues[i + 1]
                      return list.filter((c) => c.id !== next.id).map((c) => (c.id === cue.id ? mergeCues(c, next) : c))
                    })}>
                    <Combine className="size-3.5" aria-hidden />
                  </Button>
                  <Button size="sm" variant="ghost" className="h-6 px-1.5" aria-label={k('delete')} title={k('delete')}
                    onClick={() => update(cue.id, () => null)}>
                    <Trash2 className="size-3.5" aria-hidden />
                  </Button>
                </div>
              </div>
              <CueInput
                text={cueText(cue)}
                label={k('text', { n: i + 1 })}
                onFocus={() => select({ kind: 'cue', id: cue.id })}
                onText={(text) => update(cue.id, (c) => setCueText(c, text), `cue-text-${cue.id}`)}
              />
              <div className="mt-1.5 flex flex-wrap items-center gap-0.5">
                {cue.words.map((w, wi) => (
                  <span key={wi} className="flex items-center">
                    <button type="button" title={k('accentHint')}
                      onClick={() => update(cue.id, (c) => toggleAccent(c, wi))}
                      className={cn('rounded px-1 text-[11px]', w.accent ? 'bg-warning/25 text-warning' : 'text-muted hover:bg-surface-3')}>
                      {w.w}
                    </button>
                    {wi < cue.words.length - 1 && (
                      <button type="button" aria-label={k('splitAfter', { word: w.w })} title={k('split')}
                        onClick={() => update(cue.id, (c) => splitCue(c, wi) ?? c)}
                        className="rounded px-0.5 text-subtle opacity-40 hover:text-fg hover:opacity-100">
                        <Scissors className="size-3" aria-hidden />
                      </button>
                    )}
                  </span>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </Card>
  )
}

/** Text field with a local draft: spaces and half-typed words survive until they become words. */
function CueInput({ text, label, onFocus, onText }: { text: string; label: string; onFocus: () => void; onText: (t: string) => void }) {
  const [draft, setDraft] = useState(text)
  const [focused, setFocused] = useState(false)
  useEffect(() => {
    if (!focused) setDraft(text)
  }, [text, focused])
  return (
    <input
      value={focused ? draft : text}
      aria-label={label}
      onFocus={() => { setFocused(true); setDraft(text); onFocus() }}
      onBlur={() => setFocused(false)}
      onChange={(e) => {
        setDraft(e.target.value)
        if (e.target.value.trim()) onText(e.target.value)
      }}
      className="w-full rounded-lg border border-border bg-bg px-2 py-1 text-sm text-fg"
    />
  )
}
