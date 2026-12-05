// One way to report a failure: log it to main.log and tell the user in plain language.
// Use instead of an empty `catch {}`: nothing in the UI should fail silently.
import { EngineApiError } from '../api/engineClient'
import i18n from '../i18n'
import { useNotifications } from '../store/notifications'
import { errorText, toUiError, type UiError } from './errors'

export interface NotifyOptions {
  /** Log only, no toast (e.g. background refreshes that retry by themselves). */
  silent?: boolean
  /** Show the toast once per session for this key (repeated failures still go to the log). */
  once?: string
  /** Technical details to log and show instead of the ones derived from `err`. */
  detail?: string
}

const shownOnce = new Set<string>()

function isUiError(err: unknown): err is UiError {
  return typeof err === 'object' && err !== null && !(err instanceof Error) && typeof (err as UiError).code === 'string'
}

/** Technical text for the log and the "Details" dialog. */
export function errorDetail(err: unknown): string {
  if (err instanceof EngineApiError) {
    const params = Object.keys(err.params).length ? ` ${JSON.stringify(err.params)}` : ''
    return `${err.code} (HTTP ${err.status}): ${err.message}${params}`
  }
  if (err instanceof Error) return err.stack ?? `${err.name}: ${err.message}`
  if (isUiError(err)) return `${err.code}${err.params ? ` ${JSON.stringify(err.params)}` : ''}`
  try {
    return JSON.stringify(err)
  } catch {
    return String(err) // circular / exotic values: the string form is enough for the log
  }
}

/** Logs `err` (main.log, with `context`) and shows a localized toast. Returns the user-facing text. */
export function notifyError(err: unknown, context: string, opts: NotifyOptions = {}): string {
  const ui = isUiError(err) ? err : toUiError(err)
  const text = errorText(i18n.t.bind(i18n), ui, i18n.language)
  const detail = opts.detail ?? errorDetail(err)
  window.streamcut?.log({ level: 'error', scope: context, message: `${ui.code}: ${text}`, detail })
  const firstTime = !opts.once || !shownOnce.has(opts.once)
  if (!opts.silent && firstTime) {
    if (opts.once) shownOnce.add(opts.once)
    useNotifications.getState().push({ kind: 'error', text, code: ui.code, context, detail })
  }
  return text
}

/** Log a warning without bothering the user. */
export function logWarn(context: string, message: string, err?: unknown): void {
  window.streamcut?.log({ level: 'warn', scope: context, message, detail: err === undefined ? undefined : errorDetail(err) })
}

/** Test hook: forget "once" toasts. */
export function resetNotifyOnce(): void {
  shownOnce.clear()
}
