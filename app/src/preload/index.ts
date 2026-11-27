import { contextBridge, ipcRenderer, webUtils, type IpcRendererEvent } from 'electron'
import { IPC, type EngineStatus, type StreamcutBridge } from './api'

const bridge: StreamcutBridge = {
  platform: process.platform,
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
  getPathForFile: (file) => webUtils.getPathForFile(file),
  showInFolder: (path) => ipcRenderer.invoke(IPC.showInFolder, path),
}

contextBridge.exposeInMainWorld('streamcut', bridge)
