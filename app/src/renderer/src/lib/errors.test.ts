import { describe, expect, it } from 'vitest'
import i18n from '../i18n'
import { errorText } from './errors'

describe('errorText', () => {
  it('formats byte params', () => {
    expect(errorText(i18n.t, { code: 'disk_full', params: { need_bytes: 2147483648, free_bytes: 1073741824 } })).toBe(
      'Недостаточно места на диске: нужно 2 ГБ, свободно 1 ГБ.',
    )
  })

  it('falls back for unknown codes', () => {
    expect(errorText(i18n.t, { code: 'something_new' })).toBe('Неизвестная ошибка.')
  })
})
