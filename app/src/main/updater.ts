// Auto-update for the installed Windows app: electron-updater + GitHub Releases.
// Check on launch -> notice «Доступна новая версия» -> «Обновить и перезапустить» downloads the
// update (blockmap: only changed blocks when possible), quits, installs silently, starts again.
// Never forced. Off when: dev, portable exe, not Windows, «Проверять обновления» unchecked, or the
// build has no GitHub repository configured (no resources/app-update.yml — see scripts/dist.mjs).
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import type { UpdateState } from '../preload/api'

export interface UpdaterEnv {
  packaged: boolean
  platform: NodeJS.Platform
  resourcesPath: string
  env: Record<string, string | undefined>
  /** settings.json check_updates (default true). */
  checkUpdates: unknown
}

/** Why auto-update is off (null = on). */
export function updaterDisabledReason(e: UpdaterEnv, exists: (p: string) => boolean = existsSync): string | null {
  if (!e.packaged) return 'dev build'
  if (e.platform !== 'win32') return `platform ${e.platform}`
  if (e.env.PORTABLE_EXECUTABLE_DIR) return 'portable exe (no installer to update)'
  if (e.checkUpdates === false) return 'disabled in Settings'
  if (!exists(join(e.resourcesPath, 'app-update.yml'))) return 'no GitHub repository configured for this build'
  return null
}

/** Prereleases (2.0.0-beta.N) for the beta channel or when running a beta already. */
export function allowPrerelease(version: string, channel: unknown): boolean {
  return channel === 'beta' || version.includes('-')
}

type Log = { info(...a: unknown[]): void; warn(...a: unknown[]): void; error(...a: unknown[]): void }

export interface UpdaterDeps {
  version: string
  channel: unknown
  log: Log
  send(state: UpdateState): void
  /** Called right before quitAndInstall (stop the engine, skip the "keep rendering in tray" prompt). */
  beforeInstall(): Promise<void>
}

/** Wires electron-updater; returns IPC handlers. Import is lazy so dev/tests never load it. */
export async function startUpdater(deps: UpdaterDeps): Promise<{ get(): UpdateState; install(): Promise<void>; dismiss(): void }> {
  const { autoUpdater } = await import('electron-updater')
  let state: UpdateState = { state: 'idle' }
  let version: string | null = null
  const set = (next: UpdateState) => {
    state = next
    deps.send(next)
  }

  autoUpdater.logger = { info: (m: unknown) => deps.log.info(`[updater] ${String(m)}`), warn: (m: unknown) => deps.log.warn(`[updater] ${String(m)}`), error: (m: unknown) => deps.log.error(`[updater] ${String(m)}`), debug: () => undefined }
  autoUpdater.autoDownload = false // the user decides (no forced updates)
  autoUpdater.autoInstallOnAppQuit = true // downloaded but not restarted: install on the next quit
  autoUpdater.allowPrerelease = allowPrerelease(deps.version, deps.channel)
  autoUpdater.allowDowngrade = false

  autoUpdater.on('update-available', (info) => {
    version = info.version
    deps.log.info(`update available: ${info.version}`)
    set({ state: 'available', version: info.version })
  })
  autoUpdater.on('update-not-available', () => deps.log.info('no update'))
  autoUpdater.on('download-progress', (p) => {
    set({ state: 'downloading', version: version ?? '', percent: p.percent, bytesPerSecond: p.bytesPerSecond, transferred: p.transferred, total: p.total })
  })
  autoUpdater.on('update-downloaded', (info) => {
    deps.log.info(`update ${info.version} downloaded, installing`)
    set({ state: 'installing', version: info.version })
    void deps.beforeInstall().finally(() => autoUpdater.quitAndInstall(true, true)) // silent, run after
  })
  autoUpdater.on('error', (err) => {
    deps.log.warn(`update error: ${String(err)}`)
    // a failed background check (offline, no release yet) stays silent; a failed download is shown
    if (state.state === 'downloading' || state.state === 'installing') set({ state: 'error', version, message: String(err?.message ?? err) })
  })

  setTimeout(() => {
    autoUpdater.checkForUpdates().catch((err) => deps.log.warn(`update check failed: ${String(err)}`))
  }, 8000)

  return {
    get: () => state,
    install: async () => {
      if (state.state !== 'available' && state.state !== 'error') return
      set({ state: 'downloading', version: version ?? '', percent: 0, bytesPerSecond: 0, transferred: 0, total: 0 })
      await autoUpdater.downloadUpdate().catch((err) => set({ state: 'error', version, message: String(err?.message ?? err) }))
    },
    dismiss: () => set({ state: 'idle' }),
  }
}
