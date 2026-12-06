// Analysis benchmark on a copy of a project: time, device and speed per step.
// Usage: npm run bench -- "C:\path\to\project" [--device auto|cuda|cpu] [--model small|medium|turbo] [--warm] [--shared] [--llm]
//        npm run bench -- export "C:\path\to\project" [--encoders auto,cpu] [--clips 3]   (encoders compared)
// Runs `python -m streamcut_engine.bench` in the engine venv; the result JSON lands in the current folder.
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { ENGINE_DIR, requireVenv, run } from './python.mjs'

const args = process.argv.slice(2).map((a, i, all) => {
  const isPath = !a.startsWith('-') && (existsSync(a) || all[i - 1] === '--out')
  return isPath ? resolve(process.cwd(), a) : a
})
if (!args.includes('--out')) {
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace('T', '-').slice(0, 15)
  args.push('--out', resolve(process.cwd(), `bench-${stamp}.json`))
}
process.exit(run(requireVenv(), ['-m', 'streamcut_engine.bench', ...args], { cwd: ENGINE_DIR }))
