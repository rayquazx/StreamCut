// Toast stack (bottom-right) + the "Details" dialog for errors reported through lib/notify.
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Info, X } from 'lucide-react'
import { TOAST_TTL_MS, useNotifications, type Toast } from '../store/notifications'
import { Button, Card, cn } from './ui'

export function Notifications() {
  const toasts = useNotifications((s) => s.toasts)
  return (
    <>
      <div className="pointer-events-none fixed bottom-4 right-4 z-40 flex w-96 max-w-[calc(100vw-2rem)] flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <ToastItem key={t.id} toast={t} />
        ))}
      </div>
      <ErrorDialog />
    </>
  )
}

function ToastItem({ toast }: { toast: Toast }) {
  const { t } = useTranslation()
  const dismiss = useNotifications((s) => s.dismiss)
  const openDetails = useNotifications((s) => s.openDetails)
  const [hover, setHover] = useState(false)
  useEffect(() => {
    if (hover) return
    const timer = setTimeout(() => dismiss(toast.id), TOAST_TTL_MS)
    return () => clearTimeout(timer)
  }, [hover, toast.id, dismiss])
  const Icon = toast.kind === 'error' ? AlertTriangle : Info
  return (
    <div
      role={toast.kind === 'error' ? 'alert' : 'status'}
      data-testid="toast"
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      className="pointer-events-auto flex items-start gap-3 rounded-xl border border-border bg-surface-2 p-3 shadow-xl shadow-black/40"
    >
      <span className={cn('mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg', toast.kind === 'error' ? 'bg-danger/15 text-danger' : 'bg-accent/15 text-accent')}>
        <Icon className="size-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm text-fg">{toast.text}</p>
        {toast.detail && (
          <button type="button" className="mt-1 text-xs text-muted underline-offset-2 hover:text-fg hover:underline" onClick={() => openDetails(toast)}>
            {t('notifications.details')}
          </button>
        )}
      </div>
      <button type="button" aria-label={t('notifications.close')} className="text-subtle hover:text-fg" onClick={() => dismiss(toast.id)}>
        <X className="size-4" aria-hidden />
      </button>
    </div>
  )
}

function ErrorDialog() {
  const { t } = useTranslation()
  const toast = useNotifications((s) => s.details)
  const close = useNotifications((s) => s.openDetails)
  const [copied, setCopied] = useState(false)
  useEffect(() => setCopied(false), [toast])
  useEffect(() => {
    if (!toast) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && close(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toast, close])
  if (!toast) return null
  const report = [toast.text, toast.code && `code: ${toast.code}`, `where: ${toast.context}`, new Date(toast.at).toISOString(), toast.detail]
    .filter(Boolean)
    .join('\n')
  async function copy() {
    try {
      await navigator.clipboard.writeText(report)
      setCopied(true)
    } catch {
      setCopied(false) // clipboard denied: the text is still selectable in the dialog
    }
  }
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="error-dialog-title"
      onPointerDown={(e) => e.target === e.currentTarget && close(null)}>
      <Card className="flex w-full max-w-lg flex-col gap-4 p-5" data-testid="error-dialog">
        <div className="flex items-start gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-danger/15 text-danger"><AlertTriangle className="size-4" aria-hidden /></span>
          <div className="min-w-0">
            <h2 id="error-dialog-title" className="font-semibold">{t('notifications.dialogTitle')}</h2>
            <p className="mt-1 text-sm text-muted">{toast.text}</p>
          </div>
        </div>
        <pre className="num max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-ctl bg-bg p-3 text-xs text-subtle select-text">{report}</pre>
        <p className="text-xs text-subtle">{t('notifications.logsHint')}</p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" onClick={() => void window.streamcut?.openLogs()}>{t('notifications.openLogs')}</Button>
          <Button variant="secondary" onClick={() => void copy()}>{copied ? t('notifications.copied') : t('notifications.copy')}</Button>
          <Button variant="primary" autoFocus onClick={() => close(null)}>{t('notifications.close')}</Button>
        </div>
      </Card>
    </div>
  )
}
