// Where the engine, Python, ffmpeg and bundled models are, in dev and in the installed app,
// and the app data folder (Windows: %APPDATA%\StreamCut, macOS: ~/Library/Application Support/StreamCut).
import { existsSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

export interface RuntimePaths {
  engineDir: string
  pythonPath: string
  /** Extra env for the engine (bundled ffmpeg / models in the installed app). */
  env: Record<string, string>
  /** Bundled Python: keep the user's own Python installation (env vars, user site-packages) out of it. */
  isolated: boolean
}

// A Python the user installed may export these; the bundled runtime would then load foreign stdlib / packages.
const FOREIGN_PYTHON_VARS = ['PYTHONHOME', 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONUSERBASE', 'PYTHONEXECUTABLE', 'VIRTUAL_ENV', 'CONDA_PREFIX']

/** Environment for the engine process: inherited env + ours; isolated = bundled Python, no foreign Python settings. */
export function engineEnv(base: NodeJS.ProcessEnv, extra: Record<string, string>, isolated: boolean): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...base }
  if (isolated) {
    for (const key of Object.keys(env)) {
      if (FOREIGN_PYTHON_VARS.includes(key.toUpperCase())) delete env[key]
    }
    env.PYTHONNOUSERSITE = '1' // ignore %APPDATA%\Python\Python311\site-packages
  }
  return { ...env, ...extra }
}

export function pythonIn(dir: string, venv: boolean): string {
  if (process.platform === 'win32') return venv ? join(dir, 'Scripts', 'python.exe') : join(dir, 'python.exe')
  return join(dir, 'bin', 'python3')
}

/**
 * Dev: <repo>/engine with its .venv, ffmpeg from PATH / winget.
 * Installed: <resources>/engine + <resources>/python (python-build-standalone) + <resources>/ffmpeg + models.
 * Env overrides (STREAMCUT_ENGINE_DIR / STREAMCUT_PYTHON) win in both.
 */
export function runtimePaths(opts: { packaged: boolean; appPath: string; resourcesPath: string }): RuntimePaths {
  if (!opts.packaged) {
    const engineDir = process.env.STREAMCUT_ENGINE_DIR ?? resolve(opts.appPath, '..', 'engine')
    return { engineDir, pythonPath: process.env.STREAMCUT_PYTHON ?? pythonIn(join(engineDir, '.venv'), true), env: {}, isolated: false }
  }
  const res = opts.resourcesPath
  const exe = process.platform === 'win32' ? '.exe' : ''
  const env: Record<string, string> = { STREAMCUT_BUNDLED_MODELS_DIR: join(res, 'models') }
  const ffmpeg = join(res, 'ffmpeg', `ffmpeg${exe}`)
  if (existsSync(ffmpeg)) {
    env.STREAMCUT_FFMPEG = ffmpeg
    env.STREAMCUT_FFPROBE = join(res, 'ffmpeg', `ffprobe${exe}`)
  }
  return {
    engineDir: process.env.STREAMCUT_ENGINE_DIR ?? join(res, 'engine'),
    pythonPath: process.env.STREAMCUT_PYTHON ?? pythonIn(join(res, 'python'), false),
    env,
    isolated: !process.env.STREAMCUT_PYTHON,
  }
}

/** The data folder shared with the engine (settings.json, models, logs). */
export function dataDir(appData: string): string {
  // STREAMCUT_DATA_DIR: a separate profile (tests, portable use); the engine honours it too
  return process.env.STREAMCUT_DATA_DIR ?? join(appData, 'StreamCut')
}

/** Engine settings read before the app is ready (GPU switches must be set early). */
export function readEngineSettings(appData: string): Record<string, unknown> {
  const file = process.env.STREAMCUT_SETTINGS_FILE ?? join(dataDir(appData), 'settings.json')
  try {
    return JSON.parse(readFileSync(file, 'utf8')) as Record<string, unknown>
  } catch {
    return {}
  }
}

/**
 * Chromium switches for preview playback on Windows. With hardware decode + DirectComposition
 * video overlays, <video> is scanned out on its own plane; on hybrid GPUs (e.g. NVIDIA + AMD/Intel iGPU)
 * that plane can stay black while audio, the timeline and HTML overlays work. Previews are small
 * H.264 proxies, so software decode composited as a normal texture costs little and is reliable.
 * STREAMCUT_HW_VIDEO=1 keeps the hardware path (A/B checks).
 */
export function videoSwitches(platform: NodeJS.Platform, env: Record<string, string | undefined>): string[] {
  if (platform !== 'win32' || env.STREAMCUT_HW_VIDEO === '1') return []
  return ['disable-accelerated-video-decode', 'disable-direct-composition-video-overlays']
}

/** Chromium switch for the GPU choice (preview playback); the engine picks the encoder itself. */
export function gpuSwitch(gpu: unknown): string | null {
  if (gpu === 'discrete') return 'force_high_performance_gpu'
  if (gpu === 'integrated') return 'force_low_power_gpu'
  return null
}
