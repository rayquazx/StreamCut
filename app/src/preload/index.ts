import { contextBridge, ipcRenderer, webUtils, type IpcRendererEvent } from 'electron'
import { IPC, type EngineStatus, type StreamcutBridge, type UpdateState } from './api'

const bridge: StreamcutBridge = {
  platform: process.platform,
  log: (entry) => ipcRenderer.send(IPC.logWrite, entry),
  openLogs: () => ipcRenderer.invoke(IPC.logsOpen),
  updates: {
    get: () => ipcRenderer.invoke(IPC.updateGet),
    install: () => ipcRenderer.invoke(IPC.updateInstall),
    dismiss: () => ipcRenderer.invoke(IPC.updateDismiss),
    onState(cb) {
      const listener = (_: IpcRendererEvent, state: UpdateState) => cb(state)
      ipcRenderer.on(IPC.updateState, listener)
      return () => ipcRenderer.removeListener(IPC.updateState, listener)
    },
  },
  engine: {
    getStatus: () => ipcRenderer.invoke(IPC.engineGetStatus),
    restart: () => ipcRenderer.invoke(IPC.engineRestart),
    onStatus(cb) {
      const listener = (_: IpcRendererEvent, status: EngineStatus) => cb(status)
      ipcRenderer.on(IPC.engineStatus, listener)
      return () => ipcRenderer.removeListener(IPC.engineStatus, listener)
    },
  },
  pickVideoFile: () => ipcRenderer.invoke(IPC.pickVideoFile),
  pickAssetFile: (kind) => ipcRenderer.invoke(IPC.pickAssetFile, kind),
  pickFolder: (current) => ipcRenderer.invoke(IPC.pickFolder, current),
  openExternal: (url) => ipcRenderer.invoke(IPC.openExternal, url),
  openNotices: () => ipcRenderer.invoke(IPC.openNotices),
  readClipboardText: () => ipcRenderer.invoke(IPC.readClipboard),
  writeClipboardText: (text) => ipcRenderer.invoke(IPC.writeClipboard, text),
  notify: (title, body) => ipcRenderer.invoke(IPC.notify, title, body),
  loginItem: {
    get: () => ipcRenderer.invoke(IPC.loginItemGet),
    set: (on) => ipcRenderer.invoke(IPC.loginItemSet, on),
  },
  getPathForFile: (file) => webUtils.getPathForFile(file),
  showInFolder: (path) => ipcRenderer.invoke(IPC.showInFolder, path),
  createReport: () => ipcRenderer.invoke(IPC.createReport),
  secrets: {
    status: () => ipcRenderer.invoke(IPC.secretsStatus),
    setLlmKey: (key) => ipcRenderer.invoke(IPC.secretsSetLlmKey, key),
  },
}

contextBridge.exposeInMainWorld('streamcut', bridge)
