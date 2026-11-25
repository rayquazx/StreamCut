// Engine error code (+ params) -> localized message.
import type { TFunction } from 'i18next'
import { EngineApiError, type ErrorParams } from '../api/engineClient'
import { formatBytes } from './format'

export interface UiError {
  code: string
  params?: ErrorParams
}

export function toUiError(err: unknown): UiError {
  if (err instanceof EngineApiError) return { code: err.code, params: err.params }
  return { code: 'unknown' }
}

export function errorText(t: TFunction, error: UiError, lang = 'ru'): string {
  const params: Record<string, string | number> = {}
  for (const [key, value] of Object.entries(error.params ?? {})) {
    params[key.replace(/_bytes$/, '')] = key.endsWith('_bytes') && typeof value === 'number' ? formatBytes(value, lang) : value
  }
  return t(`errors.${error.code}`, { ...params, defaultValue: t('errors.unknown') })
}
