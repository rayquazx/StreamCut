import { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, Notification, protocol, shell, Tray } from 'electron'
import { statSync } from 'node:fs'
import { join } from 'node:path'
import { SUPPORTED_VIDEO_EXTENSIONS } from '@streamcut/shared'
import { EngineProcess } from './engine'
import { dataDir, gpuSwitch, readEngineSettings, runtimePaths } from './runtime'
import { initLogger, log } from './logger'
import { MEDIA_SCHEME, handleMediaRequest } from './media'
import { IPC } from '../preload/api'

const isDev = !app.isPackaged

// Must run before app "ready": lets <video> stream and seek streamcut-media:// URLs.
protocol.registerSchemesAsPrivileged([
  { scheme: MEDIA_SCHEME, privileges: { standard: true, secure: true, stream: true, supportFetchAPI: true } },
])
let mainWindow: BrowserWindow | null = null

// One data folder for the app and the engine: %APPDATA%StreamCut / ~/Library/Application Support/StreamCut
app.setPath('userData', dataDir(app.getPath('appData')))
app.setAppLogsPath(join(app.getPath('userData'), 'logs'))
const logDir = app.getPath('logs')
initLogger(logDir)

// GPU choice from Settings (laptops with two GPUs): Chromium needs it before "ready"
const gpu = gpuSwitch(readEngineSettings(app.getPath('appData')).gpu)
if (gpu) app.commandLine.appendSwitch(gpu)

const runtime = runtimePaths({ packaged: app.isPackaged, appPath: app.getAppPath(), resourcesPath: process.resourcesPath })
const engine = new EngineProcess({
  engineDir: runtime.engineDir,
  pythonPath: runtime.pythonPath,
  env: runtime.env,
  logDir,
  onLog: (line) => log.info(`[engine] ${line}`),
  onStatus: (status) => {
    log.info(`engine status: ${status.state}${status.errorCode ? ` (${status.errorCode})` : ''}`)
    mainWindow?.webContents.send(IPC.engineStatus, status)
  },
})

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
    },
  })

  mainWindow.once('ready-to-show', () => mainWindow?.show())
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
  mainWindow.webContents.on('console-message', (e) => {
    if (e.level === 'warning' || e.level === 'error') log.warn(`[renderer:${e.level}] ${e.message}`)
  })

  if (isDev && process.env.ELECTRON_RENDERER_URL) {
    void mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL)
  } else {
    void mainWindow.loadFile(join(import.meta.dirname, '../renderer/index.html'))
  }
}

// --- background render: closing the window during an export keeps rendering in the tray ---
let quitting = false
let keepRunningChecked = false
let tray: Tray | null = null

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

async function exportRunning(): Promise<boolean> {
  const tasks = await engineGet<Array<{ kind: string; status: string }>>('/tasks')
  return Boolean(tasks?.some((t) => t.kind === 'export' && (t.status === 'running' || t.status === 'queued')))
}

async function closeOrHide(): Promise<void> {
  const settings = await engineGet<{ settings: { background_render: boolean } }>('/settings')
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
  tray.setToolTip('StreamCut — идёт рендер')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Открыть StreamCut', click: () => { mainWindow?.show(); keepRunningChecked = false } },
    { label: 'Выйти', click: () => app.quit() },
  ]))
  tray.on('click', () => mainWindow?.show())
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (mainWindow?.isMinimized()) mainWindow.restore()
    mainWindow?.focus()
  })

  ipcMain.handle(IPC.engineGetStatus, () => engine.getStatus())
  ipcMain.handle(IPC.engineRestart, () => engine.restart())
  ipcMain.handle(IPC.readClipboard, () => clipboard.readText())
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
    // only release pages: the renderer never opens arbitrary URLs
    if (typeof url === 'string' && url.startsWith('https://github.com/')) await shell.openExternal(url)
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
    createWindow()
    void engine.start()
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
