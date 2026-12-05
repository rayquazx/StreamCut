// Settings: GPU for the speech recognition (CUDA libraries on demand) and the optional AI provider key.
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleCheck, Download, KeyRound, Loader2, Trash2 } from 'lucide-react'
import type { AiDeviceStatus, LlmCheckResult } from '@streamcut/shared'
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

export function LlmCard() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, update } = useSettingsStore()
  const [saved, setSaved] = useState<{ available: boolean; llmKey: boolean } | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [check, setCheck] = useState<{ ok: LlmCheckResult } | { error: string } | null>(null)
  const k = (key: string, o: Record<string, string | number> = {}) => t(`settingsCards.llm.${key}`, o)

  useEffect(() => {
    void window.streamcut?.secrets.status().then(setSaved, (err) => notifyError(err, 'settings.secrets', { silent: true }))
  }, [])

  if (!view) return null
  const s = view.settings
  const bridge = window.streamcut?.secrets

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

  return (
    <Card className="flex flex-col gap-3" data-testid="llm-card">
      <CardTitle>{k('title')}</CardTitle>
      <Segmented label={k('provider')} value={s.llm_provider}
        options={[['off', k('off')], ['anthropic', 'Anthropic'], ['openai_compatible', k('openai')]]}
        onChange={(llm_provider) => { setCheck(null); update({ llm_provider }) }} />
      {s.llm_provider !== 'off' && (
        <>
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
