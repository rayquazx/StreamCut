// Types shared by main, preload and renderer for the IPC bridge (window.streamcut).

export type EngineState = 'starting' | 'running' | 'crashed' | 'stopped'

export interface EngineStatus {
  state: EngineState
  /** Base URL, e.g. http://127.0.0.1:51234 (set while running). */
  url: string | null
  /** Per-launch auth token for REST (X-Engine-Token) and WS (?token=). */
  token: string | null
  version: string | null
  /** Stable error code for i18n (errors.<code>), e.g. python_missing. */
  errorCode: string | null
  errorDetail: string | null
  restarts: number
}

export interface StreamcutBridge {
  platform: string
  engine: {
    getStatus(): Promise<EngineStatus>
    restart(): Promise<void>
    onStatus(cb: (status: EngineStatus) => void): () => void
  }
  /** Native file dialog for a video; resolves to null when cancelled. */
  pickVideoFile(): Promise<string | null>
  /** Native dialog for an image (png only when kind is 'banner') or image/video (background). */
  pickAssetFile(kind: 'banner' | 'background'): Promise<string | null>
  /** Choose a folder (export / projects); null when cancelled. */
  pickFolder(current?: string): Promise<string | null>
  /** Open a release page (github.com only) in the browser. */
  openExternal(url: string): Promise<void>
  /** Open THIRD_PARTY_NOTICES.md (licences of bundled components). */
  openNotices(): Promise<void>
  readClipboardText(): Promise<string>
  /** Absolute path of a File from drag-n-drop (File.path is gone in modern Electron). */
  getPathForFile(file: File): string
  /** Open a folder (or reveal a file) in Explorer / Finder. */
  showInFolder(path: string): Promise<void>
}

export const IPC = {
  engineGetStatus: 'engine:get-status',
  engineRestart: 'engine:restart',
  engineStatus: 'engine:status',
  pickVideoFile: 'dialog:pick-video',
  pickAssetFile: 'dialog:pick-asset',
  pickFolder: 'dialog:pick-folder',
  openExternal: 'shell:open-external',
  openNotices: 'shell:open-notices',
  readClipboard: 'clipboard:read-text',
  showInFolder: 'shell:show-in-folder',
} as const
