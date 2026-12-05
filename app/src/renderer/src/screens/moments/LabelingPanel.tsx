import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FolderOpen, Plus, Tags } from 'lucide-react'
import type { LabelsExportResult, MomentCategory } from '@streamcut/shared'
import { Button, Card, CardTitle } from '../../components/ui'
import { CATEGORY_EMOJI, parseTimecode, timecode } from '../../lib/analysis'
import { CATEGORIES, useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'

const field = 'min-w-0 rounded-lg border border-border bg-bg px-2 py-1.5 text-xs text-fg placeholder:text-subtle'

/** «Разметка»: add a moment the engine missed and export labels.json for the quality report. */
export function LabelingPanel() {
  const { t } = useTranslation()
  const { addManual, exportLabels } = useMomentsStore()
  const duration = useProjectStore((s) => s.current?.metadata.duration_s ?? null)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [category, setCategory] = useState<MomentCategory>('funny')
  const [until, setUntil] = useState('')
  const [invalid, setInvalid] = useState<string | null>(null)
  const [saved, setSaved] = useState<LabelsExportResult | null>(null)

  const add = async () => {
    const s = parseTimecode(start)
    const e = parseTimecode(end)
    if (s == null || e == null || e - s < 1) {
      setInvalid(t('moments.labeling.badRange'))
      return
    }
    setInvalid(null)
    if (await addManual({ start: s, end: e, category })) {
      setStart('')
      setEnd('')
    }
  }

  const doExport = async () => {
    const u = until.trim() ? parseTimecode(until) : undefined
    if (u === null) {
      setInvalid(t('moments.labeling.badUntil'))
      return
    }
    setInvalid(null)
    setSaved(await exportLabels(u))
  }

  return (
    <Card className="flex flex-col gap-4 p-4" data-testid="labeling-panel">
      <div>
        <CardTitle>{t('moments.labeling.title')}</CardTitle>
        <p className="mt-1 text-xs text-subtle">{t('moments.labeling.hint')}</p>
      </div>
      <div className="flex flex-col gap-2">
        <div className="grid grid-cols-[1fr_1fr_auto] gap-2">
          <input aria-label={t('moments.labeling.start')} placeholder={t('moments.labeling.start')} value={start}
            onChange={(e) => setStart(e.target.value)} className={`${field} num`} />
          <input aria-label={t('moments.labeling.end')} placeholder={t('moments.labeling.end')} value={end}
            onChange={(e) => setEnd(e.target.value)} className={`${field} num`} />
          <select aria-label={t('moments.why.category')} value={category}
            onChange={(e) => setCategory(e.target.value as MomentCategory)} className={field}>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {CATEGORY_EMOJI[c]} {t(`moments.category.${c}`)}
              </option>
            ))}
          </select>
        </div>
        <Button variant="secondary" onClick={() => void add()}>
          <Plus className="size-4" aria-hidden />
          {t('moments.labeling.add')}
        </Button>
      </div>
      <div className="flex flex-col gap-2">
        <label className="flex items-center gap-2 text-xs text-subtle">
          <span className="shrink-0">{t('moments.labeling.until')}</span>
          <input aria-label={t('moments.labeling.until')} value={until} onChange={(e) => setUntil(e.target.value)}
            placeholder={duration ? timecode(duration) : '—'} className={`${field} num flex-1`} />
        </label>
        <Button variant="secondary" onClick={() => void doExport()}>
          <Tags className="size-4" aria-hidden />
          {t('moments.labeling.export')}
        </Button>
      </div>
      {invalid && <p className="text-xs text-danger">{invalid}</p>}
      {saved && (
        <div className="rounded-xl bg-surface-2 px-3 py-2 text-xs" data-testid="labels-saved">
          <p className="text-muted">
            {t('moments.labeling.saved', { positives: saved.positives, rejected: saved.rejected, until: timecode(saved.reviewed_until) })}
          </p>
          <button type="button" onClick={() => void window.streamcut?.showInFolder(saved.path)}
            className="mt-1 flex max-w-full items-center gap-1 text-left text-subtle hover:text-fg" title={saved.path}>
            <FolderOpen className="size-3.5 shrink-0" aria-hidden />
            <span className="truncate">{saved.path}</span>
          </button>
        </div>
      )}
    </Card>
  )
}
