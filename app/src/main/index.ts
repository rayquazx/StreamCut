import { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, Notification, protocol, safeStorage, shell, Tray } from 'electron'
import { statSync } from 'node:fs'
import os, { tmpdir } from 'node:os'
import { join } from 'node:path'
import { ENGINE_TOKEN_HEADER, SUPPORTED_VIDEO_EXTENSIONS } from '@streamcut/shared'
import { EngineProcess } from './engine'
import { dataDir, gpuSwitch, readEngineSettings, runtimePaths, videoSwitches } from './runtime'
import { initLogger, log } from './logger'
import { crashMessage, engineFailedMessage, preflight } from './startup'
import { startUpdater, updaterDisabledReason } from './updater'
import { writeReport } from './report'
import { MEDIA_SCHEME, handleMediaRequest } from './media'
import { SecretVault, pushSecrets } from './secrets'
import { IPC, type LogEntry } from '../preload/api'

const isDev = !app.isPackaged

// Must run before app "ready": lets <video> stream and seek streamcut-media:// URLs.
protocol.registerSchemesAsPrivileged([
  { scheme: MEDIA_SCHEME, privileges: { standard: true, secure: true, stream: true, supportFetchAPI: true } },
])
let mainWindow: BrowserWindow | null = null

// One data folder for the app and the engine: %APPDATA%StreamCut / ~/Library/Application Support/StreamCut
app.setPath('userData', dataDir(app.getPath('appData')))
app.setAppLogsPath(join(app.getPath('userData'), 'logs'))
let logDir = app.getPath('logs')
try {
  initLogger(logDir)
} catch {
  // %APPDATA% not writable (policy, antivirus): keep logging somewhere the user can find
  logDir = join(tmpdir(), 'StreamCut', 'logs')
  initLogger(logDir)
}

// Never close silently on someone else's PC: log it and show where the logs are.
let crashShown = false
process.on('uncaughtException', (err) => {
  log.error('uncaughtException', err)
  if (crashShown) return
  crashShown = true
  dialog.showErrorBox('StreamCut — ошибка', crashMessage(err, logDir))
})
process.on('unhandledRejection', (reason) => log.error('unhandledRejection', reason))

// GPU choice from Settings (laptops with two GPUs): Chromium needs it before "ready"
const gpu = gpuSwitch(readEngineSettings(app.getPath('appData')).gpu)
if (gpu) app.commandLine.appendSwitch(gpu)
// Black <video> with working audio on hybrid GPUs: see videoSwitches()
const videoFlags = videoSwitches(process.platform, process.env)
for (const flag of videoFlags) app.commandLine.appendSwitch(flag)

const runtime = runtimePaths({ packaged: app.isPackaged, appPath: app.getAppPath(), resourcesPath: process.resourcesPath })
const vault = new SecretVault(join(app.getPath('userData'), 'secrets.bin'), safeStorage)

/** The engine keeps the key in memory only: hand it over after every (re)start and after a change. */
async function sendSecrets(): Promise<void> {
  const { state, url, token } = engine.getStatus()
  if (state !== 'running' || !url || !token) return
  try {
    const key = await vault.llmKey()
    if (key) await pushSecrets(url, token, key)
  } catch (err) {
    log.warn(`cannot hand the API key to the engine: ${err instanceof Error ? err.message : String(err)}`)
  }
}

const engine = new EngineProcess({
  engineDir: runtime.engineDir,
  pythonPath: runtime.pythonPath,
  env: runtime.env,
  isolatePython: runtime.isolated,
  logDir,
  // first launch on another PC: antivirus scans the bundled Python, imports take much longer than in dev
  healthTimeoutMs: app.isPackaged ? 90_000 : 20_000,
  onLog: (line) => log.info(`[engine] ${line}`),
  onGiveUp: (status) => {
    log.error(`engine gave up: ${status.errorCode ?? 'unknown'}`)
    void showEngineFailed(status.errorCode, status.errorDetail)
  },
  onStatus: (status) => {
    log.info(`engine status: ${status.state}${status.errorCode ? ` (${status.errorCode})` : ''}`)
    mainWindow?.webContents.send(IPC.engineStatus, status)
    if (status.state === 'running') void sendSecrets()
  },
})

/** A renderer log line (window.streamcut.log): validated, length-capped, into main.log. */
function writeRendererLog(entry: unknown): void {
  if (!entry || typeof entry !== 'object') return
  const { level, scope, message, detail } = entry as Partial<LogEntry>
  const write = level === 'error' ? log.error : level === 'warn' ? log.warn : log.info
  const cap = (v: unknown, n: number) => String(v ?? '').slice(0, n)
  const extra = detail ? `\n${cap(detail, 8000)}` : ''
  write(`[renderer:${cap(scope, 60)}] ${cap(message, 2000)}${extra}`)
}

/** «Собрать отчёт об ошибке»: zip on the Desktop (see report.ts). */
async function createReport(): Promise<string> {
  const gpu = (await app.getGPUInfo('complete').catch(() => null)) as { gpuDevice?: Array<Record<string, unknown>> } | null
  const gpus = (gpu?.gpuDevice ?? []).map(
    (d) => `  - ${String(d.deviceString ?? d.description ?? '')} vendor=${Number(d.vendorId ?? 0).toString(16)} device=${Number(d.deviceId ?? 0).toString(16)} driver=${String(d.driverVersion ?? '?')}${d.active ? ' (active)' : ''}`,
  )
  const cpus = os.cpus()
  const system = [
    `StreamCut ${app.getVersion()} (${app.isPackaged ? 'installed' : 'dev'}${process.env.PORTABLE_EXECUTABLE_DIR ? ', portable' : ''})`,
    `Electron ${process.versions.electron}, Chromium ${process.versions.chrome}, Node ${process.versions.node}`,
    `OS: ${os.version()} ${os.release()} ${os.arch()}, locale ${app.getLocale()}`,
    `CPU: ${cpus[0]?.model ?? '?'} x${cpus.length}`,
    `RAM: ${(os.totalmem() / 1024 ** 3).toFixed(1)} GB total, ${(os.freemem() / 1024 ** 3).toFixed(1)} GB free`,
    'GPU:',
    ...(gpus.length ? gpus : ['  unknown']),
    `GPU features: ${JSON.stringify(app.getGPUFeatureStatus())}`,
    `Runtime: python=${runtime.pythonPath} engine=${runtime.engineDir} ffmpeg=${runtime.env.STREAMCUT_FFMPEG ?? 'PATH'}`,
    `Data: ${app.getPath('userData')}, logs: ${logDir}`,
  ].join('\n')
  const status = engine.getStatus()
  const engineInfo: Record<string, unknown> = { status: { ...status, token: status.token ? '***' : null } }
  if (status.url && status.token) {
    for (const path of ['/health', '/system', '/encoders', '/models']) {
      try {
        const res = await fetch(status.url + path, { headers: { [ENGINE_TOKEN_HEADER]: status.token }, signal: AbortSignal.timeout(4000) })
        engineInfo[path] = res.ok ? await res.json() : `HTTP ${res.status}`
      } catch (err) {
        engineInfo[path] = `unavailable: ${String(err)}`
      }
    }
  }
  const out = await writeReport({
    logDir,
    settingsFile: join(app.getPath('userData'), 'settings.json'),
    desktop: app.getPath('desktop'),
    home: os.homedir(),
    user: os.userInfo().username,
    system,
    engine: engineInfo,
  })
  log.info(`report written: ${out}`)
  return out
}

let updater: Awaited<ReturnType<typeof startUpdater>> | null = null

async function setupUpdates(): Promise<void> {
  const settings = readEngineSettings(app.getPath('appData'))
  const reason = updaterDisabledReason({
    packaged: app.isPackaged, platform: process.platform, resourcesPath: process.resourcesPath, env: process.env, checkUpdates: settings.check_updates,
  })
  if (reason) {
    log.info(`auto-update off: ${reason}`)
    return
  }
  try {
    updater = await startUpdater({
      version: app.getVersion(),
      channel: settings.update_channel,
      log,
      send: (state) => mainWindow?.webContents.send(IPC.updateState, state),
      beforeInstall: async () => {
        quitting = true // no "keep rendering in the tray?" prompt, before-quit lets the installer run
        await engine.stop()
      },
    })
  } catch (err) {
    log.warn(`auto-update unavailable: ${String(err)}`)
  }
}

async function showEngineFailed(errorCode: string | null, detail: string | null): Promise<void> {
  const options: Electron.MessageBoxOptions = {
    type: 'error',
    title: 'StreamCut — движок не запустился',
    message: engineFailedMessage(errorCode, detail, logDir),
    buttons: ['Перезапустить', 'Открыть папку логов', 'Закрыть'],
    defaultId: 0,
    cancelId: 2,
  }
  const { response } = mainWindow ? await dialog.showMessageBox(mainWindow, options) : await dialog.showMessageBox(options)
  if (response === 0) void engine.restart()
  else if (response === 1) void shell.openPath(logDir)
}

/** Bundled tools present, folders writable: tell the user in plain Russian instead of failing later. */
async function runPreflight(): Promise<void> {
  const settings = readEngineSettings(app.getPath('appData'))
  const problems = preflight({
    packaged: app.isPackaged,
    platform: process.platform,
    pythonPath: runtime.pythonPath,
    engineDir: runtime.engineDir,
    ffmpeg: runtime.env.STREAMCUT_FFMPEG,
    ffprobe: runtime.env.STREAMCUT_FFPROBE,
    dataDir: app.getPath('userData'),
    projectsDir: settings.projects_dir,
    exportDir: settings.export_dir, // defaults: ~/Videos/StreamCut like the engine (config.videos_dir)
  })
  if (problems.length === 0) {
    log.info('preflight: ok')
    return
  }
  log.warn(`preflight: ${problems.join(' | ')}`)
  const options: Electron.MessageBoxOptions = {
    type: 'warning',
    title: 'StreamCut — проверка при запуске',
    message: 'Что-то мешает нормальной работе:',
    detail: `${problems.map((p) => `• ${p}`).join('\n\n')}\n\nЛоги: ${logDir}`,
    buttons: ['Продолжить', 'Открыть папку логов'],
  }
  const { response } = mainWindow ? await dialog.showMessageBox(mainWindow, options) : await dialog.showMessageBox(options)
  if (response === 1) void shell.openPath(logDir)
}

function createWindow(): void {
  const isMac = process.platform === 'darwin'
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    show: false,
    backgroundColor: '#0b0b0f',
    title: 'StreamCut',
    titleBarStyle: 'hidden',
    ...(isMac
      ? { trafficLightPosition: { x: 16, y: 18 } }
      : { titleBarOverlay: { color: '#0b0b0f', symbolColor: '#a1a1aa', height: 56 } }),
    webPreferences: {
      preload: join(import.meta.dirname, '../preload/index.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      // progress (WS) keeps updating while minimized; the work itself runs in the engine and ffmpeg,
      // which opt out of Windows Efficiency mode (engine resources/power.py)
      backgroundThrottling: false,
    },
  })

  mainWindow.once('ready-to-show', () => {
    if (startHidden) showTray()
    else mainWindow?.show()
  })
  mainWindow.on('close', (e) => {
    if (quitting || keepRunningChecked) return
    e.preventDefault()
    void closeOrHide()
  })
  mainWindow.on('closed', () => {
    mainWindow = null
  })

  // Open external links in the system browser, never inside the app.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) void shell.openExternal(url)
    return { action: 'deny' }
  })
  // A file dropped outside the drop zone must not navigate the window away.
  mainWindow.webContents.on('will-navigate', (e) => e.preventDefault())
  mainWindow.webContents.on('render-process-gone', (_e, details) => {
    log.error(`renderer gone: ${details.reason} (exit ${details.exitCode})`)
    if (details.reason === 'clean-exit') return
    void dialog
      .showMessageBox({
        type: 'error',
        title: 'StreamCut — ошибка окна',
        message: `Окно приложения аварийно закрылось (${details.reason}). Обработка в движке не прервана.`,
        detail: `Логи: ${logDir}`,
        buttons: ['Перезагрузить окно', 'Открыть папку логов'],
      })
      .then(({ response }) => {
        if (response === 1) void shell.openPath(logDir)
        mainWindow?.webContents.reload()
      })
  })
  mainWindow.webContents.on('console-message', (e) => {
    if (e.level === 'warning' || e.level === 'error') log.warn(`[renderer:${e.level}] ${e.message}`)
  })

  if (isDev && process.env.ELECTRON_RENDERER_URL) {
    void mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL)
  } else {
    void mainWindow.loadFile(join(import.meta.dirname, '../renderer/index.html'))
  }
}

/** GPU state for preview problems (black video etc.): adapters, Chromium feature status, our video switches. */
function logGpu(): void {
  log.info(`video switches: ${videoFlags.join(' ') || 'none (hardware decode)'}${gpu ? `, gpu: ${gpu}` : ''}`)
  // read after the GPU process reported in: earlier it is all "disabled_software"
  app.once('gpu-info-update', () => log.info(`gpu features: ${JSON.stringify(app.getGPUFeatureStatus())}`))
  void app
    .getGPUInfo('basic')
    .then((info) => {
      const devices = (info as { gpuDevice?: Array<{ vendorId: number; deviceId: number; active: boolean }> }).gpuDevice ?? []
      const list = devices.map((d) => `${d.vendorId.toString(16)}:${d.deviceId.toString(16)}${d.active ? ' (active)' : ''}`)
      log.info(`gpu devices: ${list.join(', ') || 'unknown'}`)
    })
    .catch((err) => log.warn(`gpu info unavailable: ${String(err)}`))
  app.on('child-process-gone', (_e, details) => {
    if (details.type === 'GPU') log.warn(`GPU process gone: ${details.reason} (exit ${details.exitCode})`)
  })
}

// --- background render: closing the window during an export keeps rendering in the tray ---
let quitting = false
let keepRunningChecked = false
let tray: Tray | null = null
let trayHintShown = false
/** Started with the OS (login item): stay in the tray until the user opens the window. */
const startHidden = process.argv.includes('--hidden')

async function engineGet<T>(path: string): Promise<T | null> {
  const st = engine.getStatus()
  if (!st.url || !st.token) return null
  try {
    const res = await fetch(`${st.url}${path}`, { headers: { 'X-Engine-Token': st.token } })
    return res.ok ? ((await res.json()) as T) : null
  } catch {
    return null
  }
}

async function enginePost(path: string): Promise<void> {
  const st = engine.getStatus()
  if (!st.url || !st.token) return
  try {
    await fetch(`${st.url}${path}`, { method: 'POST', headers: { 'X-Engine-Token': st.token } })
  } catch (err) {
    log.warn(`engine ${path} failed: ${String(err)}`)
  }
}

async function exportRunning(): Promise<boolean> {
  const tasks = await engineGet<Array<{ kind: string; status: string }>>('/tasks')
  return Boolean(tasks?.some((t) => t.kind === 'export' && (t.status === 'running' || t.status === 'queued')))
}

async function closeOrHide(): Promise<void> {
  const settings = await engineGet<{ settings: { background_render: boolean; close_to_tray?: boolean } }>('/settings')
  if (settings?.settings.close_to_tray) {
    // resident mode: the window hides, the engine keeps watching channels and processing the queue
    mainWindow?.hide()
    showTray()
    if (!trayHintShown) {
      trayHintShown = true
      new Notification({ title: 'StreamCut', body: 'StreamCut свёрнут в трей и продолжает следить за каналами.' }).show()
    }
    return
  }
  if (settings?.settings.background_render && (await exportRunning())) {
    mainWindow?.hide()
    showTray()
    new Notification({ title: 'StreamCut', body: 'Рендер продолжается в фоне. Приложение закроется, когда экспорт закончится.' }).show()
    const timer = setInterval(() => {
      void exportRunning().then((busy) => {
        if (busy || mainWindow?.isVisible()) return
        clearInterval(timer)
        new Notification({ title: 'StreamCut', body: 'Экспорт готов.' }).show()
        app.quit()
      })
    }, 3000)
    return
  }
  keepRunningChecked = true
  mainWindow?.close()
}

function showTray(): void {
  if (tray) return
  const icon = nativeImage.createFromPath(join(process.resourcesPath, 'icon.png'))
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon.resize({ width: 16, height: 16 }))
  tray.setToolTip('StreamCut')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Открыть StreamCut', click: () => { mainWindow?.show(); keepRunningChecked = false } },
    { label: 'Проверить каналы', click: () => void enginePost('/channels/check-all') },
    { type: 'separator' },
    { label: 'Выйти', click: () => app.quit() },
  ]))
  tray.on('click', () => mainWindow?.show())
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (mainWindow?.isMinimized()) mainWindow.restore()
    mainWindow?.show() // also from the tray
    mainWindow?.focus()
  })

  ipcMain.handle(IPC.createReport, () => createReport())
  ipcMain.on(IPC.logWrite, (_e, entry: unknown) => writeRendererLog(entry))
  ipcMain.handle(IPC.logsOpen, () => shell.openPath(logDir))
  ipcMain.handle(IPC.updateGet, () => updater?.get() ?? { state: 'idle' })
  ipcMain.handle(IPC.updateInstall, () => updater?.install())
  ipcMain.handle(IPC.updateDismiss, () => updater?.dismiss())
  ipcMain.handle(IPC.engineGetStatus, () => engine.getStatus())
  ipcMain.handle(IPC.engineRestart, () => engine.restart())
  ipcMain.handle(IPC.secretsStatus, () => vault.status())
  ipcMain.handle(IPC.secretsSetLlmKey, async (_e, key: unknown) => {
    const status = await vault.setLlmKey(key)
    const { state, url, token } = engine.getStatus()
    if (state === 'running' && url && token) await pushSecrets(url, token, await vault.llmKey())
    log.info(`API key ${status.llmKey ? 'saved' : 'removed'}`) // never the key itself
    return status
  })
  ipcMain.handle(IPC.readClipboard, () => clipboard.readText())
  ipcMain.handle(IPC.writeClipboard, (_e, text: unknown) => {
    if (typeof text === 'string') clipboard.writeText(text.slice(0, 20_000))
  })
  ipcMain.handle(IPC.notify, (_e, title: unknown, body: unknown) => {
    if (typeof title !== 'string' || typeof body !== 'string') return
    if (mainWindow?.isVisible() && mainWindow.isFocused()) return // the in-app toast is enough
    const n = new Notification({ title: title.slice(0, 120), body: body.slice(0, 400) })
    n.on('click', () => {
      mainWindow?.show()
      mainWindow?.focus()
    })
    n.show()
  })
  ipcMain.handle(IPC.loginItemGet, () => app.getLoginItemSettings().openAtLogin)
  ipcMain.handle(IPC.loginItemSet, (_e, on: unknown) => {
    // changed only by the user's toggle in Settings; starts hidden in the tray
    app.setLoginItemSettings({ openAtLogin: on === true, args: ['--hidden'] })
    log.info(`start with the OS: ${on === true ? 'on' : 'off'}`)
    return app.getLoginItemSettings().openAtLogin
  })
  ipcMain.handle(IPC.pickVideoFile, async () => {
    const options: Electron.OpenDialogOptions = {
      properties: ['openFile'],
      filters: [{ name: 'Video', extensions: [...SUPPORTED_VIDEO_EXTENSIONS] }],
    }
    const res = mainWindow ? await dialog.showOpenDialog(mainWindow, options) : await dialog.showOpenDialog(options)
    return res.canceled ? null : (res.filePaths[0] ?? null)
  })
  ipcMain.handle(IPC.pickAssetFile, async (_e, kind: unknown) => {
    const filters =
      kind === 'banner'
        ? [{ name: 'PNG', extensions: ['png'] }]
        : kind === 'music'
          ? [{ name: 'Audio', extensions: ['mp3', 'wav', 'm4a', 'aac', 'ogg', 'flac', 'opus'] }]
          : [{ name: 'Image / Video', extensions: ['png', 'jpg', 'jpeg', 'webp', 'mp4', 'mov', 'webm', 'mkv'] }]
    const options: Electron.OpenDialogOptions = { properties: ['openFile'], filters }
    const res = mainWindow ? await dialog.showOpenDialog(mainWindow, options) : await dialog.showOpenDialog(options)
    return res.canceled ? null : (res.filePaths[0] ?? null)
  })
  ipcMain.handle(IPC.pickFolder, async (_e, current: unknown) => {
    const options: Electron.OpenDialogOptions = {
      properties: ['openDirectory', 'createDirectory'],
      ...(typeof current === 'string' && current ? { defaultPath: current } : {}),
    }
    const res = mainWindow ? await dialog.showOpenDialog(mainWindow, options) : await dialog.showOpenDialog(options)
    return res.canceled ? null : (res.filePaths[0] ?? null)
  })
  ipcMain.handle(IPC.openExternal, async (_e, url: unknown) => {
    // only release pages and the Ollama download: the renderer never opens arbitrary URLs
    if (typeof url === 'string' && (url.startsWith('https://github.com/') || url.startsWith('https://ollama.com/'))) {
      await shell.openExternal(url)
    }
  })
  ipcMain.handle(IPC.openNotices, async () => {
    const file = app.isPackaged ? join(process.resourcesPath, 'THIRD_PARTY_NOTICES.md') : join(app.getAppPath(), '..', 'THIRD_PARTY_NOTICES.md')
    await shell.openPath(file)
  })
  ipcMain.handle(IPC.showInFolder, async (_e, path: unknown) => {
    if (typeof path !== 'string' || !path) return
    try {
      if (statSync(path).isDirectory()) await shell.openPath(path)
      else shell.showItemInFolder(path)
    } catch (err) {
      log.warn(`showInFolder failed: ${String(err)}`)
    }
  })

  void app.whenReady().then(() => {
    protocol.handle(MEDIA_SCHEME, (request) => handleMediaRequest(request, engine.getStatus()))
    log.info(`StreamCut ${app.getVersion()} starting (logs: ${logDir})`)
    log.info(`runtime: python=${runtime.pythonPath} engine=${runtime.engineDir} ffmpeg=${runtime.env.STREAMCUT_FFMPEG ?? 'PATH'} isolated=${runtime.isolated}`)
    logGpu()
    createWindow()
    void engine.start()
    void runPreflight()
    void setupUpdates()
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow()
    })
  })

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit()
  })

  app.on('before-quit', (event) => {
    if (quitting) return
    event.preventDefault()
    quitting = true
    void engine.stop().finally(() => app.quit())
  })
}
