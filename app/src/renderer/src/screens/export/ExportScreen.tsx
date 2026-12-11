import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowLeft, Ban, CircleAlert, CircleCheck, Copy, FolderOpen, Info, Layers, Pause, Play, RotateCw, Rocket, Scissors, X } from 'lucide-react'
import type { ExportJob, ExportSettings } from '@streamcut/shared'
import { Badge, Button, Card, CardTitle, ProgressBar, cn, type BadgeTone } from '../../components/ui'
import { TaskActivity } from '../../components/TaskActivity'
import type { EngineClient } from '../../api/engineClient'
import { copyText } from '../../lib/clipboard'
import { exampleName } from '../../lib/exportName'
import { notifyError } from '../../lib/notify'
import { errorText } from '../../lib/errors'
import { formatBytes, formatDuration } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { liveJobs, useExportStore } from '../../store/export'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { ScreenLayout } from '../ScreenLayout'

const TONE: Record<ExportJob['status'], BadgeTone> = { queued: 'neutral', running: 'accent', done: 'success', failed: 'danger', cancelled: 'warning' }

function Seg<T extends string | number>({ label, value, options, onChange }: {
  label: string; value: T; options: Array<[T, string]>; onChange: (v: T) => void
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted">{label}</span>
      <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1 rounded-ctl border border-border bg-bg p-1">
        {options.map(([v, text]) => (
          <button key={String(v)} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
            className={cn('rounded-lg px-2.5 py-1 text-xs', value === v ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
            {text}
          </button>
        ))}
      </div>
    </div>
  )
}

function SettingsPanel({ disabled }: { disabled: boolean }) {
  const { t } = useTranslation()
  const { state, presets, update } = useExportStore()
  const project = useProjectStore((s) => s.current)
  if (!state) return null
  const s = state.settings
  const k = (key: string, o: Record<string, string | number> = {}) => t(`export.settings.${key}`, o)
  const set = (patch: Partial<ExportSettings>) => update(patch)
  const first = state.jobs[0]
  const example = exampleName(s.name_template, {
    index: first?.index ?? 1, title: first?.title ?? 'clip', category: 'funny', project: project?.name ?? '', ext: s.container,
    platform: presets.find((p) => p.id === (first?.target ?? s.preset))?.name ?? '',
  })
  const codecOptions: Array<[ExportSettings['codec'], string]> =
    s.container === 'mp4' ? [['h264', 'H.264'], ['hevc', 'HEVC']] : s.container === 'mov' ? [['h264', 'H.264'], ['prores', 'ProRes 422']] : []

  return (
    <Card className={cn('flex flex-col gap-4', disabled && 'pointer-events-none opacity-60')} aria-disabled={disabled}>
      <CardTitle>{k('batchTitle')}</CardTitle>
      <Seg label={k('preset')} value={s.preset}
        options={[...presets.map((p) => [p.id, p.name] as [ExportSettings['preset'], string]), ['custom', k('custom')]]}
        onChange={(preset) => set({ preset })} />
      {presets.find((p) => p.id === s.preset)?.note && (
        <span className="-mt-2 text-2xs text-subtle">{presets.find((p) => p.id === s.preset)?.note}</span>
      )}
      <TargetsPicker />
      <Seg label={k('container')} value={s.container} options={[['mp4', 'MP4'], ['mov', 'MOV'], ['webm', 'WebM']]}
        onChange={(container) => set({ container })} />
      {codecOptions.length > 0 && <Seg label={k('codec')} value={s.codec} options={codecOptions} onChange={(codec) => set({ codec })} />}
      <div className="grid grid-cols-2 gap-3">
        <Seg label={k('resolution')} value={s.resolution} options={[['1080p', '1080p'], ['4k', '4K']]} onChange={(resolution) => set({ resolution })} />
        <Seg label={k('fps')} value={s.fps} options={[[0, k('fpsSource')], [30, '30'], [60, '60']]} onChange={(fps) => set({ fps })} />
      </div>
      <Seg label={k('quality')} value={s.quality} options={[['high', k('high')], ['standard', k('standard')]]} onChange={(quality) => set({ quality })} />
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={s.loudnorm} onChange={(e) => set({ loudnorm: e.target.checked })} />
        <span>{k('loudnorm')}<span className="block text-2xs text-subtle">{k('loudnormHint')}</span></span>
      </label>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={s.srt} onChange={(e) => set({ srt: e.target.checked })} />
        <span>{k('srt')}<span className="block text-2xs text-subtle">{k('srtHint')}</span></span>
      </label>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={s.captions ?? true} onChange={(e) => set({ captions: e.target.checked })} />
        <span>{k('captions')}<span className="block text-2xs text-subtle">{k('captionsHint')}</span></span>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-muted">{k('name')}</span>
        <input value={s.name_template} aria-label={k('name')} onChange={(e) => e.target.value.trim() && set({ name_template: e.target.value })}
          className="num rounded-lg border border-border bg-bg px-2 py-1.5 text-sm" />
        <span className="text-2xs text-subtle">{k('nameHint')}</span>
        <span className="num truncate text-xs text-muted" data-testid="name-example">{k('example', { name: example })}</span>
      </label>
      <div className="flex flex-col gap-1">
        <span className="text-xs text-muted">{k('folder')}</span>
        <div className="flex items-center gap-2">
          <span className="num min-w-0 flex-1 truncate rounded-lg border border-border bg-bg px-2 py-1.5 text-xs" title={state.output_dir}>{state.output_dir}</span>
          <Button size="sm" variant="secondary" onClick={async () => {
            const dir = await window.streamcut?.pickFolder(state.output_dir)
            if (dir) set({ output_dir: dir })
          }}>{k('choose')}</Button>
        </div>
        {s.output_dir && <button type="button" className="self-start text-2xs text-subtle underline" onClick={() => set({ output_dir: null })}>{k('resetFolder')}</button>}
      </div>
      <p className="flex items-start gap-2 rounded-lg bg-surface-2 px-3 py-2 text-2xs text-muted">
        <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />{k('backgroundHint')}
      </p>
    </Card>
  )
}

type Target = NonNullable<ExportSettings['targets']>[number]

/** Several platforms at once: one file per platform preset, each in its own subfolder. */
function TargetsPicker() {
  const { t } = useTranslation()
  const { state, presets, update } = useExportStore()
  if (!state) return null
  const targets = state.settings.targets ?? []
  const toggle = (id: Target) => update({ targets: targets.includes(id) ? targets.filter((x) => x !== id) : [...targets, id] })
  const multi = new Set(targets).size >= 2
  return (
    <div className="flex flex-col gap-1" role="group" aria-label={t('export.settings.targets')}>
      <span className="text-xs text-muted">{t('export.settings.targets')}</span>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {presets.map((p) => (
          <label key={p.id} className="flex items-center gap-1.5 text-xs">
            <input type="checkbox" className="accent-accent" checked={targets.includes(p.id as Target)} onChange={() => toggle(p.id as Target)} />
            {p.name}
          </label>
        ))}
      </div>
      <span className={cn('text-2xs', multi ? 'text-accent' : 'text-subtle')}>
        {multi ? t('export.settings.targetsOn', { count: new Set(targets).size }) : t('export.settings.targetsHint')}
      </span>
    </div>
  )
}

/** «Все проекты: 12 клипов в 3 проектах» + «Экспортировать все одобренные». */
function ApprovedCard({ signature }: { signature: string }) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { approved, busy, loadApproved, exportAll } = useExportStore()
  useEffect(() => {
    if (client) void loadApproved()
  }, [client, signature, loadApproved])
  if (!approved || approved.projects.length === 0) return null
  const k = (key: string, o: Record<string, string | number> = {}) => t(`export.all.${key}`, o)
  return (
    <Card className="flex flex-col gap-2" data-testid="export-all">
      <CardTitle>{k('title')}</CardTitle>
      <p className="text-sm text-muted">
        {k('clips', { count: approved.clips })} · {k('projects', { count: approved.projects.length })}
        {approved.pending > 0 ? ` · ${k('pending', { count: approved.pending })}` : ` · ${k('allDone')}`}
      </p>
      <ul className="flex flex-col gap-0.5 text-xs text-subtle">
        {approved.projects.map((p) => (
          <li key={p.project_id} className="flex items-center gap-2">
            <span className="min-w-0 flex-1 truncate">{p.name}</span>
            <span className="num shrink-0">{p.status === 'done' ? k('done') : p.status === 'running' || p.status === 'started' ? k('running') : k('left', { count: p.pending })}</span>
          </li>
        ))}
      </ul>
      <Button variant="secondary" className="self-start" disabled={busy || approved.pending === 0} onClick={() => void exportAll()}>
        <Layers className="size-4" aria-hidden />
        {k('start')}
      </Button>
      <span className="text-2xs text-subtle">{k('hint')}</span>
    </Card>
  )
}

/** The caption of the job's platform (custom settings -> TikTok), ready to paste. */
async function copyCaption(client: EngineClient, projectId: string, job: ExportJob, preset: string | undefined): Promise<void> {
  try {
    const posts = await client.getClipPosts(projectId, job.moment_id)
    const platform = job.target ?? (preset && preset in posts.texts ? preset : 'tiktok')
    await copyText(posts.texts[platform] ?? '', 'export.caption')
  } catch (err) {
    notifyError(err, 'export.caption')
  }
}

/** «Показать в проводнике» on Windows, «Показать в Finder» on macOS. */
export function showLabel(t: (k: string) => string): string {
  return window.streamcut?.platform === 'darwin' ? t('export.job.showMac') : t('export.job.show')
}

/** «Готово 3 файла · 53,1 МБ · ещё 4 клипа» */
export function summaryParts(jobs: ExportJob[]): { done: number; bytes: number; left: number } {
  const done = jobs.filter((j) => j.status === 'done')
  return {
    done: done.length,
    bytes: done.reduce((a, j) => a + (j.size_bytes ?? 0), 0),
    left: jobs.filter((j) => j.status === 'queued' || j.status === 'running').length,
  }
}

function JobRow({ job, running }: { job: ExportJob; running: boolean }) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const projectId = useProjectStore((s) => s.current?.id)
  const { cancel, retry, fit, presets } = useExportStore()
  const k = (key: string, o: Record<string, string | number> = {}) => t(`export.job.${key}`, o)
  const target = job.target ? presets.find((p) => p.id === job.target)?.name ?? job.target : null
  return (
    <li className="flex items-center gap-3 rounded-xl border border-border p-3" data-testid="export-job">
      {client && projectId && (
        <img src={client.momentThumbUrl(projectId, job.moment_id)} alt="" className="h-14 w-24 shrink-0 rounded-lg object-cover" />
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex items-center gap-2">
          {job.status === 'done' ? <CircleCheck className="size-4 shrink-0 text-success" aria-label={t('export.status.done')} /> : null}
          <span className="num text-xs text-subtle">{String(job.index).padStart(2, '0')}</span>
          <span className="truncate text-sm">{job.title}</span>
          {target && <Badge tone="neutral">{target}</Badge>}
          <span className="num ml-auto shrink-0 text-xs text-muted">{formatDuration(job.duration)}</span>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <Badge tone={TONE[job.status]}>{t(`export.status.${job.status}`)}</Badge>
          {job.encoder && <span className="num text-subtle">{job.encoder}</span>}
          {job.status === 'done' && job.seconds != null && (
            <span className="num text-subtle" data-testid="job-speed">
              {k('took', { time: formatDuration(job.seconds) })}
              {job.speed ? ` · ×${job.speed.toFixed(1)}` : ''}
            </span>
          )}
          {job.status === 'running' && job.eta_s != null && <span className="num text-subtle">~{formatDuration(job.eta_s)}</span>}
          {job.too_long && <span className="flex items-center gap-1 text-warning" title={k('tooLong')}><CircleAlert className="size-3.5" aria-hidden />{k('tooLong')}</span>}
          {job.too_long && job.max_duration_s && !running && (
            <button type="button" className="flex items-center gap-1 text-warning underline hover:text-fg" onClick={() => void fit(job.moment_id, job.max_duration_s!)}>
              <Scissors className="size-3" aria-hidden />{k('fit', { time: formatDuration(job.max_duration_s) })}
            </button>
          )}
          {job.fell_back && <span className="text-warning" title={k('fellBack')}>{k('fellBack')}</span>}
          {job.status === 'done' && job.loudness_lufs != null && <span className="text-subtle">{k('loudness', { lufs: job.loudness_lufs })}</span>}
          {job.status === 'failed' && job.error && <span className="truncate text-danger" title={job.error}>{job.error}</span>}
        </div>
        {job.status === 'running' && <ProgressBar value={job.progress} />}
      </div>
      <div className="flex shrink-0 gap-1">
        {(job.status === 'queued' || job.status === 'running') && running && (
          <Button size="sm" variant="ghost" aria-label={k('cancel')} title={k('cancel')} onClick={() => void cancel(job.key)}>
            <X className="size-4" aria-hidden />
          </Button>
        )}
        {(job.status === 'failed' || job.status === 'cancelled') && (
          <Button size="sm" variant="ghost" aria-label={k('retry')} title={k('retry')} onClick={() => void retry(job.key)}>
            <RotateCw className="size-4" aria-hidden />
          </Button>
        )}
        {job.status === 'done' && client && projectId && (
          <Button size="sm" variant="ghost" aria-label={k('copyCaption')} title={k('copyCaption')}
            onClick={() => void copyCaption(client, projectId, job, useExportStore.getState().state?.settings.preset)}>
            <Copy className="size-4" aria-hidden />
          </Button>
        )}
        {job.status === 'done' && job.file && (
          <Button size="sm" variant="ghost" aria-label={showLabel(t)} title={showLabel(t)} onClick={() => void window.streamcut?.showInFolder(job.file!)}>
            <FolderOpen className="size-4" aria-hidden />
          </Button>
        )}
      </div>
    </li>
  )
}

export function ExportScreen() {
  const { t, i18n } = useTranslation()
  const go = useNavigation((s) => s.go)
  const projectId = useProjectStore((s) => s.current?.id)
  const client = useEngineStore((s) => s.client)
  const { state, error, busy, load, refresh, start, resume, cancelAll, flush } = useExportStore()
  const task = useEngineStore((s) => (state?.task_id ? s.tasks[state.task_id] : undefined))
  const paused = useEngineStore((s) => s.system?.paused ?? false)
  const jobs = liveJobs(state, task)
  const running = Boolean(task && (task.status === 'queued' || task.status === 'running'))

  useEffect(() => {
    if (client && projectId) void load()
  }, [client, projectId, load])
  useEffect(() => () => void flush(), [flush])

  // reload the full state whenever a clip changes status or the batch ends (files, encoder, loudness)
  const signature = task ? `${task.status}|${(task.items ?? []).map((i) => i.status).join(',')}` : ''
  const last = useRef('')
  useEffect(() => {
    if (signature && signature !== last.current) {
      last.current = signature
      void refresh()
    }
  }, [signature, refresh])

  const done = jobs.filter((j) => j.status === 'done').length
  const summary = summaryParts(jobs)
  const total = jobs.length
  const startable = total > 0 && !running

  const actions = (
    <div className="flex items-center gap-2">
      <Button variant="ghost" onClick={() => go('editor')}>
        <ArrowLeft className="size-4" aria-hidden />
        {t('export.toEditor')}
      </Button>
      {state && (
        <Button variant="secondary" onClick={() => void window.streamcut?.showInFolder(state.output_dir)}>
          <FolderOpen className="size-4" aria-hidden />
          {t('export.openFolder')}
        </Button>
      )}
      {running ? (
        <>
          <Button variant="secondary" onClick={() => void (paused ? client?.resumeProcessing() : client?.pauseProcessing())}>
            {paused ? <Play className="size-4" aria-hidden /> : <Pause className="size-4" aria-hidden />}
            {paused ? t('export.resume') : t('export.pause')}
          </Button>
          <Button variant="danger" onClick={() => void cancelAll()}>
            <Ban className="size-4" aria-hidden />
            {t('export.cancelAll')}
          </Button>
        </>
      ) : (
        <Button variant="primary" disabled={!startable || busy} onClick={() => void start()}>
          <Rocket className="size-4" aria-hidden />
          {t('export.start', { count: total })}
        </Button>
      )}
    </div>
  )

  return (
    <ScreenLayout title={t('screens.export.title')} subtitle={t('screens.export.subtitle')} hint={t('screens.export.hint')} actions={actions}>
      {error && <p className="mb-3 text-center text-sm text-danger">{errorText(t, error, i18n.language)}</p>}
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <Card className="flex flex-col gap-3">
          <CardTitle aside={total > 0 && <span className="num text-xs text-muted">{t('export.overall', { done, total })}</span>}>
            {t('export.queue.title')}
          </CardTitle>
          {total > 0 && <ProgressBar value={running && task ? task.progress : done / total} />}
          {running && task && <TaskActivity task={task} stallWarning={false} />}
          {total > 0 && (
            <p className="num text-sm text-muted" data-testid="export-summary">
              {t('export.summary.files', { count: summary.done })} · {formatBytes(summary.bytes, i18n.language)}
              {summary.left > 0 && <> · {t('export.summary.left', { count: summary.left })}</>}
            </p>
          )}
          {state?.interrupted && !running && (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-fg"
              data-testid="export-interrupted">
              <span className="flex items-center gap-2"><CircleAlert className="size-3.5 shrink-0 text-warning" aria-hidden />{t('export.interrupted')}</span>
              <Button size="sm" variant="primary" disabled={busy} onClick={() => void resume()}>
                <RotateCw className="size-3.5" aria-hidden />
                {t('export.continue')}
              </Button>
            </div>
          )}
          {state && (
            <div className="flex items-center justify-between gap-2 rounded-lg bg-surface-2 px-3 py-2 text-xs text-muted">
              <span>{t('export.folderAnytime')}</span>
              <button type="button" className="underline hover:text-fg" onClick={() => void window.streamcut?.showInFolder(state.output_dir)}>
                {t('export.openFolder')}
              </button>
            </div>
          )}
          {total === 0 ? (
            <p className="py-8 text-center text-sm text-subtle">{t('export.queue.empty')}</p>
          ) : (
            <ul className="flex flex-col gap-2" data-testid="export-queue">
              {jobs.map((j) => <JobRow key={j.key} job={j} running={running} />)}
            </ul>
          )}
        </Card>
        <div className="flex flex-col gap-4">
          <SettingsPanel disabled={running} />
          <ApprovedCard signature={signature} />
        </div>
      </div>
    </ScreenLayout>
  )
}
