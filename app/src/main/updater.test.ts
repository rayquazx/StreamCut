import { describe, expect, it } from 'vitest'
import { allowPrerelease, updaterDisabledReason, type UpdaterEnv } from './updater'

const base: UpdaterEnv = { packaged: true, platform: 'win32', resourcesPath: 'R', env: {}, checkUpdates: true }
const yml = (p: string) => p.replace(/\\/g, '/') === 'R/app-update.yml'

describe('updaterDisabledReason', () => {
  it('is on for the installed Windows app with a configured repository', () => {
    expect(updaterDisabledReason(base, yml)).toBeNull()
  })

  it('is off without a GitHub repository in the build (no app-update.yml): the build still works', () => {
    expect(updaterDisabledReason(base, () => false)).toMatch(/no GitHub repository/)
  })

  it('is off in dev, in the portable exe, on macOS and when unchecked in Settings', () => {
    expect(updaterDisabledReason({ ...base, packaged: false }, yml)).toBe('dev build')
    expect(updaterDisabledReason({ ...base, env: { PORTABLE_EXECUTABLE_DIR: 'D:/x' } }, yml)).toMatch(/portable/)
    expect(updaterDisabledReason({ ...base, platform: 'darwin' }, yml)).toMatch(/darwin/)
    expect(updaterDisabledReason({ ...base, checkUpdates: false }, yml)).toMatch(/Settings/)
  })
})

describe('allowPrerelease', () => {
  it('follows the beta channel and beta builds', () => {
    expect(allowPrerelease('2.0.0', 'stable')).toBe(false)
    expect(allowPrerelease('2.0.0', 'beta')).toBe(true)
    expect(allowPrerelease('2.0.0-beta.2', 'stable')).toBe(true)
  })
})
