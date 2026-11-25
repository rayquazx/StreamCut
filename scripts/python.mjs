// Helpers to locate the engine's virtualenv Python (Windows + macOS/Linux).
import { existsSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
export const ENGINE_DIR = join(ROOT, 'engine')
export const VENV_DIR = join(ENGINE_DIR, '.venv')

export function venvPython() {
  return process.platform === 'win32'
    ? join(VENV_DIR, 'Scripts', 'python.exe')
    : join(VENV_DIR, 'bin', 'python')
}

export function requireVenv() {
  const py = venvPython()
  if (!existsSync(py)) {
    console.error('Engine virtualenv not found. Run: npm run setup')
    process.exit(1)
  }
  return py
}

export function run(cmd, args, opts = {}) {
  const res = spawnSync(cmd, args, { stdio: 'inherit', ...opts })
  if (res.error) throw res.error
  return res.status ?? 1
}
