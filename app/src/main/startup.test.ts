import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { crashMessage, defaultVideosDir, engineFailedMessage, isWritable, preflight } from './startup'
import { engineEnv } from './runtime'

const dirs: string[] = []
const tmp = () => {
  const d = mkdtempSync(join(tmpdir(), 'sc-startup-'))
  dirs.push(d)
  return d
}
afterEach(() => dirs.splice(0).forEach((d) => rmSync(d, { recursive: true, force: true })))

/** A fake installed app: resources/{python/python.exe, engine/streamcut_engine, ffmpeg/*.exe}. */
function fakeResources(): { python: string; engine: string; ffmpeg: string; ffprobe: string } {
  const res = tmp()
  for (const d of ['python', 'engine/streamcut_engine', 'ffmpeg']) mkdirSync(join(res, d), { recursive: true })
  for (const f of ['python/python.exe', 'ffmpeg/ffmpeg.exe', 'ffmpeg/ffprobe.exe']) writeFileSync(join(res, f), '')
  return { python: join(res, 'python/python.exe'), engine: join(res, 'engine'), ffmpeg: join(res, 'ffmpeg/ffmpeg.exe'), ffprobe: join(res, 'ffmpeg/ffprobe.exe') }
}

describe('preflight', () => {
  it('is quiet for a complete installation with writable folders', () => {
    const r = fakeResources()
    const problems = preflight({
      packaged: true, platform: 'win32', pythonPath: r.python, engineDir: r.engine, ffmpeg: r.ffmpeg, ffprobe: r.ffprobe,
      dataDir: tmp(), projectsDir: tmp(), exportDir: tmp(),
    })
    expect(problems).toEqual([])
  })

  it('reports missing bundled tools in Russian', () => {
    const problems = preflight(
      { packaged: true, platform: 'win32', pythonPath: 'X:/none/python.exe', engineDir: 'X:/none', dataDir: tmp(), projectsDir: tmp(), exportDir: tmp() },
    )
    expect(problems.join('\n')).toMatch(/встроенный Python/)
    expect(problems.join('\n')).toMatch(/движок/)
    expect(problems.join('\n')).toMatch(/ffmpeg/)
    expect(problems.every((p) => p.includes('переустановите'))).toBe(true)
  })

  it('does not check bundled tools in dev', () => {
    expect(preflight({ packaged: false, platform: 'win32', pythonPath: 'X:/none', engineDir: 'X:/none', dataDir: tmp(), projectsDir: tmp(), exportDir: tmp() })).toEqual([])
  })

  it('reports folders that cannot be written, once per folder, defaults under Videos', () => {
    const checked: string[] = []
    const problems = preflight(
      { packaged: false, platform: 'win32', pythonPath: '', engineDir: '', dataDir: 'D:/data', projectsDir: null, exportDir: null, videosDir: 'D:/Videos' },
      (dir) => (checked.push(dir), dir === 'D:/data'),
    )
    expect(checked).toEqual(['D:/data', join('D:/Videos', 'StreamCut')]) // projects and export share the default folder
    expect(problems).toHaveLength(1)
    expect(problems[0]).toMatch(/Папка проектов недоступна для записи/)
  })
})

describe('isWritable', () => {
  it('creates the folder and leaves no probe file behind', () => {
    const dir = join(tmp(), 'a', 'b')
    expect(isWritable(dir)).toBe(true)
  })

  it('is false when the path is a file', () => {
    const file = join(tmp(), 'f')
    writeFileSync(file, '')
    expect(isWritable(join(file, 'sub'))).toBe(false)
  })
})

describe('messages', () => {
  it('crash dialog names the log folder', () => {
    expect(crashMessage(new Error('boom'), 'C:/logs')).toMatch(/boom[\s\S]*C:\/logs/)
  })

  it('engine failure explains the reason and shows the log tail', () => {
    const text = engineFailedMessage('engine_crashed', 'line1\nImportError: DLL load failed', 'C:/logs')
    expect(text).toMatch(/Не удалось запустить движок/)
    expect(text).toMatch(/DLL load failed/)
    expect(engineFailedMessage('engine_start_timeout', null, 'L')).toMatch(/антивирус/)
  })

  it('default Videos folder follows the engine', () => {
    expect(defaultVideosDir('win32', 'C:/Users/u')).toBe(join('C:/Users/u', 'Videos'))
    expect(defaultVideosDir('darwin', '/Users/u')).toBe(join('/Users/u', 'Movies'))
  })
})

describe('engineEnv', () => {
  const base = { PATH: 'p', PYTHONHOME: 'C:/Python311', pythonpath: 'x', PYTHONSTARTUP: 's', VIRTUAL_ENV: 'v', OTHER: 'o' }

  it('isolates the bundled Python from the user’s Python', () => {
    const env = engineEnv(base, { STREAMCUT_FFMPEG: 'f' }, true)
    expect(env).toMatchObject({ PATH: 'p', OTHER: 'o', PYTHONNOUSERSITE: '1', STREAMCUT_FFMPEG: 'f' })
    for (const k of ['PYTHONHOME', 'pythonpath', 'PYTHONSTARTUP', 'VIRTUAL_ENV']) expect(env[k]).toBeUndefined()
  })

  it('keeps everything in dev (the .venv may rely on it)', () => {
    expect(engineEnv(base, {}, false)).toMatchObject(base)
  })
})
