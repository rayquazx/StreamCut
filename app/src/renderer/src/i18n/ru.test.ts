import { describe, expect, it } from 'vitest'
import ru from './ru.json'

function leaves(obj: unknown, prefix = ''): Array<[string, unknown]> {
  if (typeof obj !== 'object' || obj === null) return [[prefix, obj]]
  return Object.entries(obj).flatMap(([k, v]) => leaves(v, prefix ? `${prefix}.${k}` : k))
}

describe('ru locale', () => {
  it('has only non-empty string values', () => {
    for (const [key, value] of leaves(ru)) {
      expect(typeof value, key).toBe('string')
      expect((value as string).trim(), key).not.toBe('')
    }
  })

  it('covers every screen and task status', () => {
    for (const s of ['source', 'moments', 'composition', 'editor', 'export', 'library', 'channels', 'history', 'settings']) {
      expect(ru.nav).toHaveProperty(s)
      expect(ru.screens).toHaveProperty(s)
    }
    for (const s of ['queued', 'running', 'done', 'failed', 'cancelled']) {
      expect(ru.task.status).toHaveProperty(s)
    }
  })
})
