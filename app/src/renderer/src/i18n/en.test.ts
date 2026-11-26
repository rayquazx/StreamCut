import { describe, expect, it } from 'vitest'
import en from './en.json'
import ru from './ru.json'

const PLURAL = /_(zero|one|two|few|many|other)$/

function keys(obj: unknown, prefix = ''): string[] {
  if (typeof obj !== 'object' || obj === null) return [prefix]
  return Object.entries(obj).flatMap(([k, v]) => keys(v, prefix ? `${prefix}.${k}` : k))
}

const base = (list: string[]) => [...new Set(list.map((k) => k.replace(PLURAL, '')))].sort()

describe('en locale', () => {
  it('has the same keys as ru (plural forms per language aside)', () => {
    expect(base(keys(en))).toEqual(base(keys(ru)))
  })

  it('keeps the same {{placeholders}} in every string', () => {
    const vars = (s: string) => [...s.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort()
    const flat = (obj: unknown, prefix = ''): Array<[string, string]> =>
      typeof obj === 'object' && obj !== null
        ? Object.entries(obj).flatMap(([k, v]) => flat(v, prefix ? `${prefix}.${k}` : k))
        : [[prefix, String(obj)]]
    const enMap = Object.fromEntries(flat(en).map(([k, v]) => [k.replace(PLURAL, ''), v]))
    for (const [k, v] of flat(ru)) {
      const key = k.replace(PLURAL, '')
      expect(vars(enMap[key] ?? ''), key).toEqual(vars(v))
    }
  })

  it('has English plural forms where ru has plurals', () => {
    for (const k of keys(ru).filter((x) => x.endsWith('_few'))) {
      const stem = k.replace(/_few$/, '')
      expect(keys(en), stem).toContain(`${stem}_one`)
      expect(keys(en), stem).toContain(`${stem}_other`)
    }
  })
})
