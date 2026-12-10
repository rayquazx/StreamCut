// «Шаблоны»: save this clip's look (layout, subtitle style, overlays, music) and apply saved looks.
// Used on Composition and in the clip editor; the look's files travel with it between projects.
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Bookmark, Loader2, Trash2, Undo2 } from 'lucide-react'
import type { LookTemplate } from '@streamcut/shared'
import { Button, Card, CardTitle } from './ui'
import { useEngineStore } from '../store/engine'
import { TEMPLATE_PARTS, useTemplatesStore, type TemplatePart } from '../store/templates'

export function TemplatesCard({ projectId, momentId }: { projectId: string; momentId: string }) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { items, loaded, busy, last, load, save, remove, apply, undo } = useTemplatesStore()
  const [naming, setNaming] = useState(false)
  const [name, setName] = useState('')
  const [parts, setParts] = useState<TemplatePart[]>([...TEMPLATE_PARTS])
  const k = (key: string, o: Record<string, string | number> = {}) => t(`templates.${key}`, o)

  useEffect(() => {
    if (client && !loaded) void load()
  }, [client, loaded, load])

  const submit = async () => {
    if (!name.trim() || parts.length === 0) return
    if (await save(projectId, momentId, name, parts)) {
      setNaming(false)
      setName('')
    }
  }
  const togglePart = (p: TemplatePart) => setParts((cur) => (cur.includes(p) ? cur.filter((x) => x !== p) : [...cur, p]))
  const lastHere = last && last.projectId === projectId ? last : null
  const lastName = lastHere ? items.find((x) => x.id === lastHere.template)?.name ?? '' : ''

  return (
    <Card className="flex flex-col gap-3 p-4" data-testid="templates-card">
      <CardTitle aside={busy && <Loader2 className="size-3.5 animate-spin text-muted" aria-hidden />}>{k('title')}</CardTitle>
      {lastHere && (
        <div className="flex items-center justify-between gap-2 rounded-lg bg-surface-2 px-3 py-2 text-xs" data-testid="template-applied">
          <span className="min-w-0 truncate">
            {k('applied', { name: lastName, count: lastHere.result.clips })}
            {(lastHere.result.skipped ?? []).length > 0 && <span className="block text-[11px] text-subtle">{k('skipped')}</span>}
          </span>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void undo()}>
            <Undo2 className="size-3.5" aria-hidden />{k('undo')}
          </Button>
        </div>
      )}
      {items.length === 0 && loaded && <p className="text-xs text-muted">{k('empty')}</p>}
      <ul className="flex flex-col gap-2">
        {items.map((tpl) => (
          <TemplateRow key={tpl.id} tpl={tpl} busy={busy}
            onApply={(scope) => void apply(projectId, tpl.id, scope, momentId)} onRemove={() => void remove(tpl.id)} />
        ))}
      </ul>
      {naming ? (
        <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
          <input autoFocus value={name} maxLength={60} placeholder={k('namePlaceholder')} aria-label={k('name')}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && void submit()}
            className="rounded-lg border border-border bg-bg px-2 py-1.5 text-sm select-text" />
          <div className="flex flex-wrap gap-x-3 gap-y-1" role="group" aria-label={k('parts')}>
            {TEMPLATE_PARTS.map((p) => (
              <label key={p} className="flex items-center gap-1.5 text-xs">
                <input type="checkbox" className="accent-accent" checked={parts.includes(p)} onChange={() => togglePart(p)} />
                {k(`part.${p}`)}
              </label>
            ))}
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="primary" disabled={busy || !name.trim() || parts.length === 0} onClick={() => void submit()}>{k('save')}</Button>
            <Button size="sm" variant="ghost" onClick={() => setNaming(false)}>{t('common.cancel')}</Button>
          </div>
        </div>
      ) : (
        <Button size="sm" variant="secondary" className="self-start" onClick={() => setNaming(true)}>
          <Bookmark className="size-3.5" aria-hidden />{k('saveAs')}
        </Button>
      )}
    </Card>
  )
}

function TemplateRow({ tpl, busy, onApply, onRemove }: {
  tpl: LookTemplate; busy: boolean; onApply: (scope: 'clip' | 'selected') => void; onRemove: () => void
}) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const k = (key: string, o: Record<string, string | number> = {}) => t(`templates.${key}`, o)
  return (
    <li className="flex items-center gap-2 rounded-lg border border-border p-2" data-testid="template-row">
      {client && tpl.has_thumb ? (
        <img src={client.templateThumbUrl(tpl.id)} alt="" className="h-14 w-8 shrink-0 rounded object-cover" />
      ) : (
        <div className="grid h-14 w-8 shrink-0 place-items-center rounded bg-surface-3"><Bookmark className="size-3.5 text-subtle" aria-hidden /></div>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="truncate text-sm">{tpl.name}</span>
        <span className="truncate text-[11px] text-subtle">{tpl.parts.map((p) => k(`part.${p}`)).join(' · ')}</span>
        <div className="flex flex-wrap gap-1">
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => onApply('clip')}>{k('applyClip')}</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => onApply('selected')}>{k('applyAll')}</Button>
        </div>
      </div>
      <Button size="sm" variant="ghost" aria-label={k('remove', { name: tpl.name })} title={k('remove', { name: tpl.name })} onClick={onRemove}>
        <Trash2 className="size-3.5" aria-hidden />
      </Button>
    </li>
  )
}
