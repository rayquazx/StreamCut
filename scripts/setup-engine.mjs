// Creates engine/.venv with Python 3.11+ and installs the engine in editable mode.
// Usage: npm run setup
import { existsSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { ENGINE_DIR, VENV_DIR, venvPython, run } from './python.mjs'

const candidates =
  process.platform === 'win32'
    ? [['py', ['-3.11']], ['py', ['-3.12']], ['python', []]]
    : [['python3.11', []], ['python3.12', []], ['python3', []]]

function findPython() {
  for (const [cmd, pre] of candidates) {
    const r = spawnSync(cmd, [...pre, '-c', 'import sys; print(sys.version_info[:2] >= (3, 11))'], {
      encoding: 'utf8',
    })
    if (r.status === 0 && r.stdout.trim() === 'True') return [cmd, pre]
  }
  return null
}

if (!existsSync(venvPython())) {
  const found = findPython()
  if (!found) {
    console.error('Python 3.11+ not found. Install it from https://www.python.org/downloads/')
    process.exit(1)
  }
  const [cmd, pre] = found
  console.log(`Creating venv with: ${cmd} ${pre.join(' ')}`)
  if (run(cmd, [...pre, '-m', 'venv', VENV_DIR]) !== 0) process.exit(1)
}

const py = venvPython()
let code = run(py, ['-m', 'pip', 'install', '--upgrade', 'pip', '-q'])
if (code === 0) code = run(py, ['-m', 'pip', 'install', '-e', '.[dev]', '-q'], { cwd: ENGINE_DIR })
process.exit(code)
