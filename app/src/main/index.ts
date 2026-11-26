import { app, BrowserWindow, clipboard, dialog, ipcMain, protocol, shell } from 'electron'
import { statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { SUPPORTED_VIDEO_EXTENSIONS } from '@streamcut/shared'
import { EngineProcess, defaultPythonPath } from './engine'
import { initLogger, log } from './logger'
import { MEDIA_SCHEME, handleMediaRequest } from './media'
import { IPC } from '../preload/api'

const isDev = !app.isPackaged

// Must run before app "ready": lets <video> stream and seek streamcut-media:// URLs.
protocol.registerSchemesAsPrivileged([
  { scheme: MEDIA_SCHEME, privileges: { standard: true, secure: true, stream: true, supportFetchAPI: true } },
])
let mainWindow: BrowserWindow | null = null

function engineDir(): string {
  if (process.env.STREAMCUT_ENGINE_DIR) return process.env.STREAMCUT_ENGINE_DIR
  // Dev: <repo>/engine. Packaged layout (bundled runtime) comes in stage 7.
  return isDev ? resolve(app.getAppPath(), '..', 'engine') : join(process.resourcesPath, 'engine')
}

const logDir = app.getPath('logs')
initLogger(logDir)

const engine = new EngineProcess({
  engineDir: engineDir(),
  pythonPath: process.env.STREAMCUT_PYTHON ?? defaultPythonPath(engineDir()),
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

  let quitting = false
  app.on('before-quit', (event) => {
    if (quitting) return
    event.preventDefault()
    quitting = true
    void engine.stop().finally(() => app.quit())
  })
}
