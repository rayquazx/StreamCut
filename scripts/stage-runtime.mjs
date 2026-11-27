#!/usr/bin/env node
// Prepares everything the installer carries next to the Electron app:
//   app/build-resources/<platform>-<arch>/{python, engine, ffmpeg, models, icon.png}
//
//   node scripts/stage-runtime.mjs [--platform win|mac] [--arch x64|arm64]
//                                  [--ffmpeg-dir <folder with ffmpeg(.exe) + ffprobe(.exe)>]
//                                  [--models-dir <already downloaded models>]
//                                  [--python-dir <local CPython 3.11 install to copy (Windows, offline builds)>]
//
// - python/  python-build-standalone CPython 3.11 (pinned, sha256-checked) + the engine's
//            dependencies from engine/pyproject.toml (no dev extras). The engine runs as
//            `python -m streamcut_engine` exactly like in dev, and «Обновить yt-dlp» keeps
//            working through pip (a frozen PyInstaller build could not update yt-dlp).
// - engine/  engine source, config/, assets/fonts (same layout as the repo).
// - ffmpeg/  ffmpeg + ffprobe (GPL build: libx264/libx265 are the CPU fallback) + LICENSE.
// - models/  whisper-small, sentiment, yamnet, yunet (downloaded by the engine's own catalog
//            with its checksums); whisper-medium is fetched on first use, as in the app.
import { createHash } from 'node:crypto'
import { cpSync, createWriteStream, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { pipeline } from 'node:stream/promises'
import { Readable } from 'node:stream'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]]] : acc), []),
)
const platform = args.platform ?? (process.platform === 'darwin' ? 'mac' : 'win')
const arch = args.arch ?? (process.arch === 'arm64' ? 'arm64' : 'x64')
const out = join(root, 'app', 'build-resources', `${platform}-${arch}`)
const cacheDir = join(root, '.build-cache')

// --- pinned downloads ------------------------------------------------------------------
const PBS = '20261026'
const PY = '3.11.18'
const PYTHON = {
  'win-x64': ['x86_64-pc-windows-msvc', '75cb501dc11c7b55c6b447c58e4910bce5b1f609f1017328b4f3a858dfaf5428'],
  'mac-arm64': ['aarch64-apple-darwin', 'cba3455e18516fbe8668cff2820c9b6a53447c552d612443c2b2fb60d390a908'],
  'mac-x64': ['x86_64-apple-darwin', 'a85474bcc78a98ca6b0070d8d615b0494b912b960239e6f18cc12d648f2dc270'],
}
// macOS requires a verified archive containing both tools for the runner architecture.
const macFfmpeg = { url: process.env.FFMPEG_URL, sha256: process.env.FFMPEG_SHA256,
                    source: process.env.FFMPEG_SOURCE_URL }
const FFMPEG = {
  'win-x64': { url: 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build.zip', sha256: 'f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48',
               source: 'https://github.com/GyanD/codexffmpeg/releases/tag/9.1 (sources: https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz)' },
  'mac-arm64': macFfmpeg,
  'mac-x64': macFfmpeg,
}
const MODELS = ['whisper-small', 'sentiment', 'yamnet', 'yunet']

const key = `${platform}-${arch}`
if (!PYTHON[key]) throw new Error(`Unsupported runtime target: ${key}`)
if (platform === 'mac' && !args['ffmpeg-dir'] &&
    (!macFfmpeg.url || !/^[0-9a-f]{64}$/i.test(macFfmpeg.sha256 ?? '') || !macFfmpeg.source)) {
  throw new Error('Set FFMPEG_URL, FFMPEG_SHA256 and FFMPEG_SOURCE_URL for a macOS archive containing ffmpeg and ffprobe.')
}
const exe = platform === 'win' ? '.exe' : ''
const log = (...a) => console.log('[stage]', ...a)

async function download(url, dst, sha256) {
  mkdirSync(dirname(dst), { recursive: true })
  if (!existsSync(dst)) {
    log('download', url)
    const res = await fetch(url, { headers: { 'User-Agent': 'StreamCut-build' }, redirect: 'follow' })
    if (!res.ok || !res.body) throw new Error(`${url}: HTTP ${res.status}`)
    await pipeline(Readable.fromWeb(res.body), createWriteStream(dst + '.part'))
    renameSync(dst + '.part', dst)
  }
  const got = createHash('sha256').update(readFileSync(dst)).digest('hex')
  if (sha256 && got !== sha256) {
    rmSync(dst)
    throw new Error(`${url}: sha256 ${got} != pinned ${sha256}`)
  }
  if (!sha256) log(`sha256 of ${url}: ${got} (pin it in scripts/stage-runtime.mjs)`)
  return got
}

function extract(archive, dst) {
  mkdirSync(dst, { recursive: true })
  // tar on Windows 10+/macOS handles .tar.gz and .zip (bsdtar)
  execFileSync('tar', ['-xf', archive, '-C', dst], { stdio: 'inherit' })
}

/** engine/pyproject.toml [project] dependencies, read with the runtime's own tomllib (no extras / dev). */
function engineDeps(py) {
  const code = 'import json,tomllib;print(json.dumps(tomllib.load(open("engine/pyproject.toml","rb"))["project"]["dependencies"]))'
  return JSON.parse(execFileSync(py, ['-c', code], { cwd: root }).toString())
}

/** Offline/local alternative: copy the core of an installed CPython 3.11 (no site-packages, tests, docs, Tk). */
function copyLocalPython(src) {
  const dst = join(out, 'python')
  const skip = /[\\/](Lib[\\/](site-packages|test|idlelib|tkinter|turtledemo|__pycache__)|Scripts|Doc|tcl|Tools|include|libs)([\\/]|$)/i
  cpSync(src, dst, { recursive: true, filter: (p) => !skip.test(p.slice(src.length)) })
  const py = join(dst, 'python.exe')
  execFileSync(py, ['-m', 'ensurepip', '--default-pip'], { stdio: 'inherit' })
  return py
}

async function stagePython() {
  if (args['python-dir']) {
    const py = copyLocalPython(args['python-dir'])
    log('pip install engine dependencies')
    execFileSync(py, ['-m', 'pip', 'install', '--no-cache-dir', '--disable-pip-version-check', ...engineDeps(py)], { stdio: 'inherit' })
    execFileSync(py, ['-m', 'pip', 'check'], { stdio: 'inherit' })
    return py
  }
  const [triple, sha] = PYTHON[key]
  const name = `cpython-${PY}+${PBS}-${triple}-install_only.tar.gz`
  const archive = join(cacheDir, name)
  await download(`https://github.com/astral-sh/python-build-standalone/releases/download/${PBS}/${encodeURIComponent(name)}`, archive, sha)
  const tmp = join(cacheDir, `py-${key}`)
  rmSync(tmp, { recursive: true, force: true })
  extract(archive, tmp)
  renameSync(join(tmp, 'python'), join(out, 'python'))
  rmSync(tmp, { recursive: true, force: true })
  const py = platform === 'win' ? join(out, 'python', 'python.exe') : join(out, 'python', 'bin', 'python3')
  log('pip install engine dependencies')
  execFileSync(py, ['-m', 'pip', 'install', '--no-cache-dir', '--disable-pip-version-check', ...engineDeps(py)], { stdio: 'inherit' })
  execFileSync(py, ['-m', 'pip', 'check'], { stdio: 'inherit' })
  return py
}

function stageEngine() {
  const dst = join(out, 'engine')
  for (const part of ['streamcut_engine', 'config', 'assets', 'pyproject.toml']) {
    cpSync(join(root, 'engine', part), join(dst, part), {
      recursive: true,
      filter: (src) => !/__pycache__|\.pyc$|\.pytest_cache/.test(src),
    })
  }
}

async function stageFfmpeg() {
  const dst = join(out, 'ffmpeg')
  mkdirSync(dst, { recursive: true })
  if (args['ffmpeg-dir']) {
    for (const tool of ['ffmpeg', 'ffprobe']) cpSync(join(args['ffmpeg-dir'], tool + exe), join(dst, tool + exe))
    const hashes = ['ffmpeg', 'ffprobe'].map((tool) => {
      const name = tool + exe
      return `${name} SHA256: ${createHash('sha256').update(readFileSync(join(dst, name))).digest('hex')}`
    })
    const source = process.env.FFMPEG_SOURCE_URL || 'Upstream source not specified for this local build.'
    writeFileSync(join(dst, 'SOURCE.txt'), ['Locally supplied binaries', ...hashes, source, ''].join('\n'))
  } else {
    const spec = FFMPEG[key]
    const archive = join(cacheDir, `ffmpeg-${key}.zip`)
    const sha = await download(spec.url, archive, spec.sha256)
    const tmp = join(cacheDir, `ff-${key}`)
    rmSync(tmp, { recursive: true, force: true })
    extract(archive, tmp)
    const find = (name) => execFileSync(platform === 'win' ? 'where' : 'find', platform === 'win' ? ['/r', tmp, name] : [tmp, '-name', name])
      .toString().split(/\r?\n/).filter(Boolean)[0]
    for (const tool of ['ffmpeg', 'ffprobe']) {
      const found = find(tool + exe)
      if (!found) throw new Error(`${tool} not found in ${spec.url}`)
      cpSync(found, join(dst, tool + exe))
    }
    writeFileSync(join(dst, 'SOURCE.txt'), `Binary: ${spec.url}\nsha256: ${sha}\n${spec.source}\n`)
    rmSync(tmp, { recursive: true, force: true })
  }
  const conf = execFileSync(join(dst, 'ffmpeg' + exe), ['-hide_banner', '-buildconf']).toString()
  const gpl = conf.includes('--enable-gpl')
  writeFileSync(join(dst, 'BUILDCONF.txt'), conf)
  cpSync(join(root, 'licenses', gpl ? 'GPL-3.0.txt' : 'LGPL-2.1.txt'), join(dst, 'LICENSE.txt'))
  log(`ffmpeg licence: ${gpl ? 'GPL (libx264/libx265 inside)' : 'LGPL'}`)
  for (const need of ['--enable-libass', '--enable-libvpx', '--enable-libopus', '--enable-libx264', '--enable-libx265']) {
    if (!conf.includes(need)) throw new Error(`ffmpeg build lacks ${need}`)
  }
}

function stageModels(py) {
  const dst = join(out, 'models')
  if (args['models-dir']) {
    for (const m of MODELS) cpSync(join(args['models-dir'], m), join(dst, m), { recursive: true })
    return
  }
  const code = [
    'import threading',
    'from streamcut_engine.models import ensure_model',
    ...MODELS.map((m) => `ensure_model(${JSON.stringify(m)}, threading.Event())`),
  ].join('\n')
  execFileSync(py, ['-c', code], { cwd: join(out, 'engine'), stdio: 'inherit', env: { ...process.env, STREAMCUT_MODELS_DIR: dst } })
}

rmSync(out, { recursive: true, force: true })
mkdirSync(out, { recursive: true })
stageEngine()
const py = await stagePython()
await stageFfmpeg()
stageModels(py)
cpSync(join(root, 'app', 'build', 'icon.png'), join(out, 'icon.png'))
execFileSync(process.execPath, [join(root, 'scripts', 'notices.mjs'), '--python', py,
  '--output', join(out, 'THIRD_PARTY_NOTICES.md')], { stdio: 'inherit' })
cpSync(join(root, 'licenses'), join(out, 'licenses'), { recursive: true })
log('done:', out)
