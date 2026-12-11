import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, Cpu, Download, Loader2, RotateCw, Scissors, XCircle } from 'lucide-react'
import type { WhisperModelName } from '@streamcut/shared'
import { Badge, Button, Card, HintBar, cn } from '../../components/ui'
import { formatBytes } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { useSettingsStore } from '../../store/settings'
import { useSetupStore } from '../../store/setup'
import { WIZARD_STEPS, chosenModel, gpuAvailable, hardwareEncoder, recommendedModel, useWizardStore } from '../../store/wizard'
import { Segmented, Toggle, row } from '../SettingsCards'
import { DownloadProgress } from './DownloadProgress'

const MODELS: WhisperModelName[] = ['small', 'medium', 'turbo']
/** Below this the download and the first projects will not fit comfortably. */
const LOW_DISK_BYTES = 10 * 1024 ** 3

/** First launch: language → system check → speech model → download. */
export function SetupWizard() {
  const { t } = useTranslation()
  const step = useWizardStore((s) => s.step)
  const skipAll = useWizardStore((s) => s.skipAll)
  const name = WIZARD_STEPS[step]

  return (
    <div className="flex h-full items-center justify-center overflow-y-auto p-8" data-testid="setup-wizard">
      <div className="flex w-full max-w-xl flex-col gap-4">
        <Card className="flex flex-col gap-5 p-7">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-xl bg-accent-gradient">
              <Scissors className="size-5 text-white" aria-hidden />
            </span>
            <div>
              <h1 className="text-xl font-semibold">{t('wizard.title')}</h1>
              <p className="text-sm text-muted">{t(`wizard.${name}.subtitle`)}</p>
            </div>
          </div>
          <Steps current={step} />
          {name === 'language' && <LanguageStep />}
          {name === 'system' && <SystemStep />}
          {name === 'model' && <ModelStep />}
          {name === 'download' && <DownloadStep />}
        </Card>
        <div className="flex items-center justify-between gap-3">
          <HintBar>{t(`wizard.${name}.hint`)}</HintBar>
          {name !== 'download' && (
            <Button variant="ghost" size="sm" className="shrink-0" onClick={() => void skipAll()}>
              {t('wizard.skip')}
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}

function Steps({ current }: { current: number }) {
  const { t } = useTranslation()
  return (
    <ol className="grid grid-cols-4 gap-2" aria-label={t('wizard.stepsLabel')}>
      {WIZARD_STEPS.map((s, i) => (
        <li key={s} aria-current={i === current ? 'step' : undefined} className="flex flex-col gap-1.5">
          <span className={cn('h-1 rounded-full', i <= current ? 'bg-accent-gradient' : 'bg-surface-3')} />
          <span className={cn('text-2xs', i === current ? 'text-fg' : 'text-subtle')}>
            {i + 1}. {t(`wizard.${s}.name`)}
          </span>
        </li>
      ))}
    </ol>
  )
}

function Nav({ children, back = true }: { children: ReactNode; back?: boolean }) {
  const { t } = useTranslation()
  const prev = useWizardStore((s) => s.back)
  return (
    <div className="flex items-center justify-between gap-2">
      {back ? (
        <Button variant="ghost" onClick={prev}>
          <ArrowLeft className="size-4" aria-hidden />
          {t('wizard.back')}
        </Button>
      ) : (
        <span />
      )}
      <div className="flex items-center gap-2">{children}</div>
    </div>
  )
}

function NextButton({ onClick, children }: { onClick?: () => void; children?: ReactNode }) {
  const { t } = useTranslation()
  const next = useWizardStore((s) => s.next)
  return (
    <Button variant="primary" onClick={onClick ?? next}>
      {children ?? t('wizard.next')}
      <ArrowRight className="size-4" aria-hidden />
    </Button>
  )
}

function LanguageStep() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  const k = (key: string) => t(`settingsCards.language.${key}`)
  return (
    <>
      {view ? (
        <div className="flex flex-col gap-4">
          {row(k('ui'), <Segmented label={k('ui')} value={view.settings.language}
            options={[['ru', 'Русский'], ['en', 'English']]} onChange={(language) => update({ language })} />)}
          {row(k('speech'), <Segmented label={k('speech')} value={view.settings.speech_language}
            options={[['auto', k('auto')], ['ru', k('ru')], ['en', k('en')]]} onChange={(speech_language) => update({ speech_language })} />)}
          <p className="text-xs text-subtle">{t('wizard.language.speechHint')}</p>
        </div>
      ) : (
        <Loader2 className="size-5 animate-spin text-muted" aria-hidden />
      )}
      <Nav back={false}>
        <NextButton />
      </Nav>
    </>
  )
}

type Tone = 'ok' | 'warn' | 'bad'

function CheckRow({ tone, label, value }: { tone: Tone; label: string; value: ReactNode }) {
  const Icon = tone === 'ok' ? CheckCircle2 : tone === 'warn' ? AlertTriangle : XCircle
  return (
    <li className="flex items-start justify-between gap-3 rounded-xl bg-surface-2 px-3 py-2.5 text-sm" data-tone={tone}>
      <span className="flex items-center gap-2">
        <Icon className={cn('size-4 shrink-0', tone === 'ok' ? 'text-success' : tone === 'warn' ? 'text-warning' : 'text-danger')} aria-hidden />
        {label}
      </span>
      <span className="text-right text-xs text-muted">{value}</span>
    </li>
  )
}

function SystemStep() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { check, checking, useGpu, loadSystem, setUseGpu } = useWizardStore()
  const { view, update } = useSettingsStore()
  const k = (key: string, o: Record<string, unknown> = {}) => t(`wizard.system.${key}`, o)

  useEffect(() => {
    if (client && !check) void loadSystem()
  }, [client, check, loadSystem])

  if (!check) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted">
        <Loader2 className="size-4 animate-spin" aria-hidden />
        {k('checking')}
      </div>
    )
  }

  const ffmpeg = check.tools?.ffmpeg
  const nvidia = check.gpus?.adapters.find((a) => a.vendor === 'nvidia')
  const gpuNames = check.gpus?.adapters.map((a) => a.name).join(', ')
  const hw = hardwareEncoder(check.encoders)
  const disk = check.system?.disks[0]
  const canGpu = gpuAvailable(check.ai)
  const unknown = k('unknown')

  return (
    <>
      <ul className="flex flex-col gap-2" aria-label={k('listLabel')}>
        <CheckRow tone={ffmpeg?.available ? 'ok' : 'bad'} label="FFmpeg"
          value={ffmpeg?.available ? (ffmpeg.version?.split('-')[0] ?? k('found')) : k('ffmpegMissing')} />
        <CheckRow tone={check.gpus ? (check.gpus.adapters.length ? 'ok' : 'warn') : 'warn'} label={k('gpu')}
          value={check.gpus ? gpuNames || k('noGpu') : unknown} />
        <CheckRow tone={hw ? 'ok' : 'warn'} label={k('encoder')}
          value={check.encoders ? (hw ? hw.label : k('cpuEncoder')) : unknown} />
        <CheckRow tone={canGpu ? 'ok' : 'warn'} label={k('speech')}
          value={canGpu ? k('cudaReady', { name: nvidia?.name ?? 'NVIDIA' }) : k('cpuOnly')} />
        <CheckRow tone={disk ? (disk.free_bytes < LOW_DISK_BYTES ? 'warn' : 'ok') : 'warn'} label={k('disk')}
          value={disk ? k('free', { size: formatBytes(disk.free_bytes, i18n.language), path: disk.path }) : unknown} />
      </ul>

      <div className="flex flex-col gap-3">
        {canGpu && (
          <Toggle label={k('useGpu')}
            hint={check.ai?.runtime_installed ? k('useGpuReady') : k('useGpuHint', { size: formatBytes(check.ai?.runtime_bytes ?? 0, i18n.language) })}
            checked={useGpu} onChange={setUseGpu} />
        )}
        {view && (
          <Toggle label={k('updates')} hint={k('updatesHint')} checked={view.settings.check_updates}
            onChange={(check_updates) => update({ check_updates })} />
        )}
      </div>

      <Nav>
        <Button variant="ghost" disabled={checking} onClick={() => void loadSystem()}>
          {checking ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <RotateCw className="size-4" aria-hidden />}
          {k('recheck')}
        </Button>
        <NextButton />
      </Nav>
    </>
  )
}

function ModelStep() {
  const { t, i18n } = useTranslation()
  const { check, useGpu, model, setModel, startDownload } = useWizardStore()
  const current = chosenModel({ model, useGpu })
  const recommended = recommendedModel(useGpu)
  const installed = (id: string) => !!check?.models?.find((m) => m.id === id)?.installed
  // nothing to fetch: the button says «Далее», the download step only confirms
  const ready = installed(`whisper-${current}`) && (!useGpu || !!check?.ai?.runtime_installed)
  const k = (key: string) => t(`screens.settings.model.${key}`)
  return (
    <>
      <div role="radiogroup" aria-label={t('wizard.model.name')} className="flex flex-col gap-2">
        {MODELS.map((name) => {
          const info = check?.models?.find((m) => m.id === `whisper-${name}`)
          const selected = current === name
          return (
            <button key={name} type="button" role="radio" aria-checked={selected} onClick={() => setModel(name)}
              className={cn('flex items-start justify-between gap-3 rounded-xl border p-3 text-left text-sm transition',
                selected ? 'border-accent bg-surface-2' : 'border-border hover:bg-surface-2')}>
              <span className="flex flex-col gap-0.5">
                <span className="flex flex-wrap items-center gap-2 font-medium">
                  {k(`${name}.label`)}
                  {name === recommended && <Badge tone="accent">{t('wizard.model.recommended')}</Badge>}
                </span>
                <span className="text-xs text-muted">{name === 'small' ? t('wizard.model.smallHint') : k(`${name}.hint`)}</span>
              </span>
              <span className="num shrink-0 text-xs text-subtle">
                {info?.installed ? `✓ ${k('installed')}` : info ? formatBytes(info.approx_bytes, i18n.language) : ''}
              </span>
            </button>
          )
        })}
      </div>
      <p className="flex items-center gap-2 text-xs text-subtle">
        <Cpu className="size-3.5" aria-hidden />
        {useGpu ? t('wizard.model.onGpu') : t('wizard.model.onCpu')}
      </p>
      <Nav>
        <NextButton onClick={() => void startDownload()}>
          {!ready && <Download className="size-4" aria-hidden />}
          {ready ? t('wizard.next') : t('wizard.model.download')}
        </NextButton>
      </Nav>
    </>
  )
}

function DownloadStep() {
  const { t } = useTranslation()
  const { phase, start } = useSetupStore()
  const finish = useWizardStore((s) => s.finish)
  const done = phase === 'done'
  return (
    <>
      {done && <p className="text-sm text-success" role="status">{t('wizard.download.done')}</p>}
      <DownloadProgress />
      <Nav back={!done && phase !== 'downloading'}>
        {phase === 'failed' && (
          <Button variant="secondary" onClick={() => void start()}>
            <RotateCw className="size-4" aria-hidden />
            {t('common.retry')}
          </Button>
        )}
        {done ? (
          <NextButton onClick={() => void finish()}>{t('wizard.download.start')}</NextButton>
        ) : (
          <Button variant="ghost" onClick={() => void finish()}>
            {t('wizard.download.later')}
          </Button>
        )}
      </Nav>
    </>
  )
}
