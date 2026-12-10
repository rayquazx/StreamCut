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

/** Auto-update (installed Windows app, electron-updater + GitHub Releases). */
export type UpdateState =
  | { state: 'idle' }
  | { state: 'available'; version: string }
  | { state: 'downloading'; version: string; percent: number; bytesPerSecond: number; transferred: number; total: number }
  | { state: 'installing'; version: string }
  | { state: 'error'; version: string | null; message: string }

export type LogLevel = 'info' | 'warn' | 'error'

/** One renderer log line for main.log (scope = where it happened, detail = stack / engine message). */
export interface LogEntry {
  level: LogLevel
  scope: string
  message: string
  detail?: string
}

export interface StreamcutBridge {
  platform: string
  /** Write to main.log (fire-and-forget: never blocks the UI). */
  log(entry: LogEntry): void
  /** Open the logs folder in Explorer / Finder. */
  openLogs(): Promise<void>
  updates: {
    get(): Promise<UpdateState>
    /** Download the new version, then quit, install and start it again. */
    install(): Promise<void>
    /** Hide the notice until the next launch. */
    dismiss(): Promise<void>
    onState(cb: (state: UpdateState) => void): () => void
  }
  engine: {
    getStatus(): Promise<EngineStatus>
    restart(): Promise<void>
    onStatus(cb: (status: EngineStatus) => void): () => void
  }
  /** Native file dialog for a video; resolves to null when cancelled. */
  pickVideoFile(): Promise<string | null>
  /** Native dialog for an image (png only when kind is 'banner') or image/video (background). */
  pickAssetFile(kind: 'banner' | 'background' | 'music'): Promise<string | null>
  /** Choose a folder (export / projects); null when cancelled. */
  pickFolder(current?: string): Promise<string | null>
  /** Open a release page (github.com only) in the browser. */
  openExternal(url: string): Promise<void>
  /** Open THIRD_PARTY_NOTICES.md (licences of bundled components). */
  openNotices(): Promise<void>
  readClipboardText(): Promise<string>
  /** Put text on the clipboard (captions, hashtags). */
  writeClipboardText(text: string): Promise<void>
  /** A system notification, shown only while the window is hidden or not focused. */
  notify(title: string, body: string): Promise<void>
  /** Start with the OS (hidden, in the tray). Only changed by the user's toggle. */
  loginItem: {
    get(): Promise<boolean>
    set(on: boolean): Promise<boolean>
  }
  /** Absolute path of a File from drag-n-drop (File.path is gone in modern Electron). */
  getPathForFile(file: File): string
  /** Open a folder (or reveal a file) in Explorer / Finder. */
  showInFolder(path: string): Promise<void>
  /** Zip logs + versions + system info (personal data removed) to the Desktop; resolves to its path. */
  createReport(): Promise<string>
  /** The optional AI provider key: stored encrypted by the main process; never readable back here. */
  secrets: {
    status(): Promise<SecretsStatus>
    /** Save the key (null / '' removes it) and hand it to the engine. */
    setLlmKey(key: string | null): Promise<SecretsStatus>
  }
}

export interface SecretsStatus {
  /** Encryption works on this machine. */
  available: boolean
  llmKey: boolean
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
  writeClipboard: 'clipboard:write-text',
  showInFolder: 'shell:show-in-folder',
  createReport: 'report:create',
  logWrite: 'log:write',
  logsOpen: 'logs:open',
  updateGet: 'update:get',
  updateInstall: 'update:install',
  updateDismiss: 'update:dismiss',
  updateState: 'update:state',
  secretsStatus: 'secrets:status',
  secretsSetLlmKey: 'secrets:set-llm-key',
  notify: 'notify:show',
  loginItemGet: 'login-item:get',
  loginItemSet: 'login-item:set',
} as const
