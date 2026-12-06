// Settings: GPU for the speech recognition (CUDA libraries on demand) and the moment classifier:
// free local Ollama by default, or an OpenAI-compatible server / cloud key.
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleCheck, Download, KeyRound, Loader2, Trash2 } from 'lucide-react'
import type { AiDeviceStatus, LlmCheckResult, LlmStatus } from '@streamcut/shared'
import { Button, Card, CardTitle, ProgressBar } from '../components/ui'
import { errorText, toUiError } from '../lib/errors'
import { formatBytes } from '../lib/format'
import { notifyError } from '../lib/notify'
import { isActive, useEngineStore } from '../store/engine'
import { useSettingsStore } from '../store/settings'
import { Segmented } from './SettingsCards'

const INPUT = 'num w-full rounded-lg border border-border bg-bg px-2 py-1.5 text-sm'

export function AiDeviceCard() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, update } = useSettingsStore()
  const [status, setStatus] = useState<AiDeviceStatus | null>(null)
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))
  const downloading = task ? isActive(task) : false
  const k = (key: string, o: Record<string, string | number> = {}) => t(`settingsCards.ai.${key}`, o)

  const refresh = useCallback(() => {
    if (client) void client.getAiDevice().then(setStatus, (err) => notifyError(err, 'settings.aiDevice', { silent: true }))
  }, [client])
  useEffect(refresh, [refresh, task?.status])

  if (!view) return null
  async function download() {
    try {
      setTaskId((await client!.downloadModel('cuda-runtime')).id)
    } catch (err) {
      notifyError(err, 'settings.cudaDownload')
    }
  }

  const noGpu = status != null && status.cuda_devices === 0
  return (
    <Card className="flex flex-col gap-3" data-testid="ai-device-card">
      <CardTitle>{k('title')}</CardTitle>
      <Segmented label={k('title')} value={view.settings.ai_device}
        options={[['auto', k('auto')], ['cuda', k('cuda')], ['cpu', k('cpu')]]}
        onChange={(ai_device) => update({ ai_device })} />
      {status == null ? (
        <span className="flex items-center gap-2 text-xs text-subtle"><Loader2 className="size-3.5 animate-spin" aria-hidden />{k('probing')}</span>
      ) : !status.supported ? (
        <span className="text-xs text-muted">{k('unsupported')}</span>
      ) : noGpu ? (
        <span className="text-xs text-muted">{k('noGpu')}</span>
      ) : status.runtime_installed ? (
        <span className="flex items-center gap-1.5 text-xs text-success"><CircleCheck className="size-3.5" aria-hidden />{k('installed')}</span>
      ) : (
        <div className="flex flex-col gap-2 rounded-lg bg-surface-2 px-3 py-2">
          <span className="text-xs text-muted">{k('needRuntime', { size: formatBytes(status.runtime_bytes, i18n.language) })}</span>
          {downloading && task ? (
            <ProgressBar value={task.progress} />
          ) : (
            <Button size="sm" variant="primary" className="self-start" onClick={() => void download()}>
              <Download className="size-3.5" aria-hidden />{k('download')}
            </Button>
          )}
          {task?.status === 'failed' && (
            <span className="text-xs text-danger">{errorText(t, { code: task.error_code ?? 'unknown' }, i18n.language)}</span>
          )}
        </div>
      )}
      {status?.last_device && (
        <span className="text-xs text-muted" data-testid="ai-last-device">
          {status.last_device === 'cuda' ? k('lastCuda') : status.last_error ? k('lastCpuBecause', { reason: status.last_error }) : k('lastCpu')}
        </span>
      )}
      <span className="text-[11px] text-subtle">{k('hint')}</span>
    </Card>
  )
}

const OLLAMA_DOWNLOAD = 'https://ollama.com/download'

export function LlmCard() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, update } = useSettingsStore()
  const [saved, setSaved] = useState<{ available: boolean; llmKey: boolean } | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [check, setCheck] = useState<{ ok: LlmCheckResult } | { error: string } | null>(null)
  const [status, setStatus] = useState<LlmStatus | null>(null)
  const [pullId, setPullId] = useState<string | null>(null)
  const pull = useEngineStore((s) => (pullId ? s.tasks[pullId] : undefined))
  const pulling = pull ? isActive(pull) : false
  const k = (key: string, o: Record<string, string | number> = {}) => t(`settingsCards.llm.${key}`, o)
  const provider = view?.settings.llm_provider
  const ollamaModel = view?.settings.ollama_model

  useEffect(() => {
    void window.streamcut?.secrets.status().then(setSaved, (err) => notifyError(err, 'settings.secrets', { silent: true }))
  }, [])
  useEffect(() => {
    if (!client) return
    // re-probe when the provider / model changes or a model download ends; a short delay lets settings save first
    const timer = setTimeout(() => {
      void client.getLlmStatus().then(setStatus, (err) => notifyError(err, 'settings.llmStatus', { silent: true }))
    }, 450)
    return () => clearTimeout(timer)
  }, [client, provider, ollamaModel, pull?.status])

  if (!view) return null
  const s = view.settings
  const bridge = window.streamcut?.secrets
  const local = s.llm_provider === 'auto' || s.llm_provider === 'ollama'
  const cloud = s.llm_provider === 'openai_compatible' || s.llm_provider === 'anthropic'

  async function setKey(key: string | null) {
    if (!bridge) return
    setBusy(true)
    setCheck(null)
    try {
      setSaved(await bridge.setLlmKey(key))
      setDraft('')
    } catch (err) {
      notifyError(err, 'settings.secrets')
    } finally {
      setBusy(false)
    }
  }

  async function runCheck() {
    if (!client) return
    setBusy(true)
    try {
      setCheck({ ok: await client.checkLlm() })
    } catch (err) {
      setCheck({ error: errorText(t, toUiError(err), i18n.language) })
    } finally {
      setBusy(false)
    }
  }

  async function pullModel() {
    try {
      setPullId((await client!.pullOllamaModel()).id)
    } catch (err) {
      notifyError(err, 'settings.ollamaPull')
    }
  }

  const ollama = status?.ollama
  return (
    <Card className="flex flex-col gap-3" data-testid="llm-card">
      <CardTitle>{k('title')}</CardTitle>
      <Segmented label={k('provider')} value={s.llm_provider === 'ollama' ? 'auto' : s.llm_provider}
        options={[['auto', k('local')], ['openai_compatible', k('openai')], ['anthropic', 'Anthropic'], ['off', k('off')]]}
        onChange={(llm_provider) => { setCheck(null); update({ llm_provider }) }} />
      {local && (
        <>
          <div className="flex flex-col gap-2 rounded-lg bg-surface-2 px-3 py-2 text-xs" data-testid="ollama-status">
            {status == null ? (
              <span className="flex items-center gap-2 text-subtle"><Loader2 className="size-3.5 animate-spin" aria-hidden />{k('probing')}</span>
            ) : !ollama?.running ? (
              <>
                <span className="text-muted">{k('ollamaMissing')}</span>
                <Button size="sm" variant="primary" className="self-start" onClick={() => void window.streamcut?.openExternal(OLLAMA_DOWNLOAD)}>
                  <Download className="size-3.5" aria-hidden />{k('ollamaGet')}
                </Button>
              </>
            ) : ollama.has_model ? (
              <span className="flex items-center gap-1.5 text-success"><CircleCheck className="size-3.5" aria-hidden />{k('ollamaReady', { model: ollama.model })}</span>
            ) : (
              <>
                <span className="text-muted">{k('ollamaNoModel', { model: ollama.model })}</span>
                {pulling && pull ? <ProgressBar value={pull.progress} /> : (
                  <Button size="sm" variant="primary" className="self-start" onClick={() => void pullModel()}>
                    <Download className="size-3.5" aria-hidden />{k('ollamaPull')}
                  </Button>
                )}
              </>
            )}
            {pull?.status === 'failed' && (
              <span className="text-danger">{errorText(t, { code: pull.error_code ?? 'unknown' }, i18n.language)}</span>
            )}
          </div>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted">{k('ollamaModel')}</span>
            <input className={INPUT} value={s.ollama_model} aria-label={k('ollamaModel')}
              onChange={(e) => update({ ollama_model: e.target.value.trim() || 'qwen2.5:7b-instruct' })} />
          </label>
        </>
      )}
      {cloud && (
        <>
          <span className="rounded-lg bg-warning/10 px-3 py-2 text-xs text-warning" data-testid="llm-privacy">
            {s.llm_provider === 'anthropic' ? k('anthropicCheckOnly') : k('cloudPrivacy')}
          </span>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted">{k('baseUrl')}</span>
            <input className={INPUT} value={s.llm_base_url ?? ''} aria-label={k('baseUrl')}
              placeholder={s.llm_provider === 'anthropic' ? 'https://api.anthropic.com/v1' : 'https://api.openai.com/v1'}
              onChange={(e) => update({ llm_base_url: e.target.value.trim() || null })} />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted">{k('model')}</span>
            <input className={INPUT} value={s.llm_model ?? ''} aria-label={k('model')}
              onChange={(e) => update({ llm_model: e.target.value.trim() || null })} />
          </label>
          {saved?.llmKey ? (
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="flex items-center gap-1.5 text-success" data-testid="llm-key-saved"><KeyRound className="size-3.5" aria-hidden />{k('saved')}</span>
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => void setKey(null)}>
                <Trash2 className="size-3.5" aria-hidden />{k('remove')}
              </Button>
            </div>
          ) : (
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (draft.trim()) void setKey(draft) }}>
              <input type="password" autoComplete="off" spellCheck={false} className={INPUT} value={draft} aria-label={k('key')}
                placeholder={k('key')} onChange={(e) => setDraft(e.target.value)} disabled={saved?.available === false} />
              <Button size="sm" type="submit" disabled={busy || !draft.trim() || saved?.available === false}>{k('save')}</Button>
            </form>
          )}
          {saved?.available === false && <span className="text-xs text-danger">{k('noSecureStorage')}</span>}
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="secondary" disabled={busy || !saved?.llmKey} onClick={() => void runCheck()}>
              {busy ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : null}{k('check')}
            </Button>
            {check && 'ok' in check && (
              <span className="text-xs text-success" data-testid="llm-check">
                {check.ok.model_found === false ? k('okNoModel', { model: s.llm_model ?? '' }) : k('ok')}
              </span>
            )}
            {check && 'error' in check && <span className="text-xs text-danger" data-testid="llm-check">{check.error}</span>}
          </div>
        </>
      )}
      <span className="text-[11px] text-subtle">{k('hint')}</span>
    </Card>
  )
}

/** Hint on the analysis card: an NVIDIA GPU is there but its CUDA libraries are not, offer the download. */
export function GpuBoostHint() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const device = useSettingsStore((s) => s.view?.settings.ai_device)
  const [status, setStatus] = useState<AiDeviceStatus | null>(null)
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))

  useEffect(() => {
    if (client) void client.getAiDevice().then(setStatus, (err) => notifyError(err, 'analysis.aiDevice', { silent: true }))
  }, [client, task?.status])

  if (!status || !status.supported || status.cuda_devices === 0 || device === 'cpu') return null
  if (status.runtime_installed) {
    return task?.status === 'done' ? (
      <p className="flex items-center gap-1.5 text-xs text-success" data-testid="gpu-boost-done">
        <CircleCheck className="size-3.5" aria-hidden />{t('moments.gpuBoost.done')}
      </p>
    ) : null
  }
  const downloading = task ? isActive(task) : false
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-surface-2 px-3 py-2.5" data-testid="gpu-boost">
      <span className="text-sm">{t('moments.gpuBoost.text', { size: formatBytes(status.runtime_bytes, i18n.language) })}</span>
      {downloading && task ? (
        <ProgressBar value={task.progress} />
      ) : (
        <Button size="sm" className="self-start" onClick={() => {
          void client?.downloadModel('cuda-runtime').then((x) => setTaskId(x.id), (err) => notifyError(err, 'settings.cudaDownload'))
        }}>
          <Download className="size-3.5" aria-hidden />{t('moments.gpuBoost.download')}
        </Button>
      )}
      {task?.status === 'failed' && (
        <span className="text-xs text-danger">{errorText(t, { code: task.error_code ?? 'unknown' }, i18n.language)}</span>
      )}
    </div>
  )
}
