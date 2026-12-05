// Detection quality report against labels.json files exported from the Moments screen.
// Usage: npm run eval -- "C:\path\to\project\labels.json" [--mode auto|rules|ai] [--out report.json]
// Runs `python -m streamcut_engine.eval` in the engine venv; relative paths are resolved from here.
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { ENGINE_DIR, requireVenv, run } from './python.mjs'

const args = process.argv.slice(2).map((a, i, all) => {
  const isPath = !a.startsWith('-') && (existsSync(a) || all[i - 1] === '--out')
  return isPath ? resolve(process.cwd(), a) : a
})
process.exit(run(requireVenv(), ['-m', 'streamcut_engine.eval', ...args], { cwd: ENGINE_DIR }))
