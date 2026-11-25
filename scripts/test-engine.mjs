// Runs pytest inside the engine venv. Extra args are passed through.
// Usage: npm run test:engine -- -k health
import { ENGINE_DIR, requireVenv, run } from './python.mjs'

process.exit(run(requireVenv(), ['-m', 'pytest', ...process.argv.slice(2)], { cwd: ENGINE_DIR }))
