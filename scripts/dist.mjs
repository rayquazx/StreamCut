#!/usr/bin/env node
// Builds the Windows release in one command:
//   npm run dist                        stage runtime (Python+engine+ffmpeg+small models) -> build -> installers in release/
//   npm run dist -- --skip-stage        reuse app/build-resources/win-x64 (only app code changed)
//   npm run dist -- --models-dir <dir>  (and --python-dir / --ffmpeg-dir) passed to stage-runtime.mjs (offline builds)
//   npm run release                     same + upload to GitHub Releases as a draft (needs GH_TOKEN)
//
// Auto-update: the GitHub repository comes from engine/config/app.yaml `release_repo: owner/name`
// (or env STREAMCUT_RELEASE_REPO). Set -> electron-builder writes resources/app-update.yml and
// latest.yml, the installed app updates itself. Empty -> everything still builds; auto-update is off.
import { execSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const argv = process.argv.slice(2)
const publish = argv.includes('--publish')
const skipStage = argv.includes('--skip-stage')
const log = (...a) => console.log('[dist]', ...a)
const run = (cmd) => {
  log(cmd)
  execSync(cmd, { cwd: root, stdio: 'inherit' })
}
const quote = (s) => (/[\s"]/.test(s) ? `"${s.replace(/"/g, '\\"')}"` : s)

/** "owner/name" or null. */
export function releaseRepo() {
  const env = process.env.STREAMCUT_RELEASE_REPO?.trim()
  if (env) return env
  const yaml = readFileSync(join(root, 'engine', 'config', 'app.yaml'), 'utf8')
  const m = /^release_repo:\s*["']?([^"'\s#]*)["']?/m.exec(yaml)
  return m && m[1] ? m[1] : null
}

const repo = releaseRepo()
if (repo && !/^[\w.-]+\/[\w.-]+$/.test(repo)) throw new Error(`release_repo must be "owner/name", got "${repo}"`)
if (publish && !repo) throw new Error('npm run release needs engine/config/app.yaml release_repo: owner/name')
if (publish && !process.env.GH_TOKEN) throw new Error('npm run release needs a GitHub token in $env:GH_TOKEN (scope: repo)')

if (skipStage) {
  run('node scripts/stage-runtime.mjs --platform win --arch x64 --engine-only') // engine code + version stay current
} else {
  const passthrough = []
  for (const flag of ['--python-dir', '--ffmpeg-dir', '--models-dir']) {
    const i = argv.indexOf(flag)
    if (i >= 0) passthrough.push(flag, quote(argv[i + 1]))
  }
  run(['node scripts/stage-runtime.mjs --platform win --arch x64', ...passthrough].join(' '))
}
run('npm run build')

// --nsis-only: just the installer (faster test builds); default: setup + portable + zip
const targets = argv.includes('--nsis-only') ? ' nsis' : ''
const builder = [`npm exec --workspace app -- electron-builder --win${targets} --x64`, `--publish ${publish ? 'always' : 'never'}`]
const testUrl = process.env.STREAMCUT_UPDATE_URL?.trim()
if (testUrl) {
  // local update test only (a static server with latest.yml + setup + blockmap): never send such a build to users
  if (publish) throw new Error('STREAMCUT_UPDATE_URL is for local tests, unset it for npm run release')
  builder.push(`-c.publish.provider=generic -c.publish.url=${testUrl}`)
  log(`auto-update: TEST server ${testUrl}`)
} else if (repo) {
  const [owner, name] = repo.split('/')
  builder.push(`-c.publish.provider=github -c.publish.owner=${owner} -c.publish.repo=${name} -c.publish.releaseType=draft`)
  log(`auto-update: GitHub ${repo}`)
} else {
  log('auto-update: off (engine/config/app.yaml release_repo is empty)')
}
run(builder.join(' '))
log(`done: ${join(root, 'release')}`)
