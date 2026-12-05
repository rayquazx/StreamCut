import { execFileSync } from 'node:child_process'
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { redact, tail, writeReport, zip } from './report'

const dirs: string[] = []
const tmp = () => {
  const d = mkdtempSync(join(tmpdir(), 'sc-report-'))
  dirs.push(d)
  return d
}
afterEach(() => dirs.splice(0).forEach((d) => rmSync(d, { recursive: true, force: true })))

describe('redact', () => {
  const home = 'C:\\Users\\Андрій Петренко'
  it('removes the profile path, user name and tokens', () => {
    const text = [
      'project C:\\Users\\Андрій Петренко\\Videos\\StreamCut\\проекты\\Стрим',
      'json "C:\\\\Users\\\\Андрій Петренко\\\\Videos"',
      'slash C:/Users/Андрій Петренко/AppData',
      'GET /projects/x/poster?token=abcdef123&v=1',
      'X-Engine-Token: 0123456789abcdef0123456789abcdef',
      `raw ${'ab'.repeat(24)}`,
      'login Андрій Петренко said hi',
    ].join('\n')
    const out = redact(text, home, 'Андрій Петренко')
    expect(out).not.toMatch(/Андрій|Петренко|abcdef123|0123456789abcdef/)
    expect(out).toContain('%USERPROFILE%\\Videos\\StreamCut\\проекты\\Стрим')
    expect(out).toContain('%USERPROFILE%/AppData')
    expect(out).toContain('token=***&v=1')
    expect(out).toContain('<user> said hi')
  })
})

describe('tail', () => {
  it('keeps the last bytes on whole lines', async () => {
    const f = join(tmp(), 'a.log')
    writeFileSync(f, Array.from({ length: 100 }, (_, i) => `line ${i}`).join('\n'))
    const t = (await tail(f, 60))!
    expect(t).toMatch(/^\[… first \d+ bytes skipped …\]\nline \d+/)
    expect(t.endsWith('line 99')).toBe(true)
    expect(await tail(join(tmp(), 'none.log'))).toBeNull()
  })
})

describe('writeReport', () => {
  it('writes a zip that Windows can open, with logs, settings and system info', async () => {
    const root = tmp()
    const logs = join(root, 'logs')
    mkdirSync(logs)
    writeFileSync(join(logs, 'main.log'), 'started from C:\\Users\\Bob\\AppData\\Local\\Programs\\StreamCut token=feedface\n')
    writeFileSync(join(logs, 'engine.log'), 'engine ok\n')
    writeFileSync(join(root, 'settings.json'), '{"projects_dir":"C:\\\\Users\\\\Bob\\\\Videos\\\\x"}')
    const out = await writeReport({
      logDir: logs, settingsFile: join(root, 'settings.json'), desktop: root, home: 'C:\\Users\\Bob', user: 'Bob',
      system: 'StreamCut 2.0.0\nGPU: Intel', engine: { '/health': { version: '2.0.0' } }, now: new Date(2026, 10, 29, 12, 5),
    })
    expect(out).toBe(join(root, 'StreamCut-report-20261129-1205.zip'))
    expect(readFileSync(out).subarray(0, 2).toString()).toBe('PK')
    if (process.platform === 'win32') {
      const dest = join(root, 'x')
      execFileSync('powershell', ['-NoProfile', '-Command', `Expand-Archive -LiteralPath '${out}' -DestinationPath '${dest}'`])
      expect(readFileSync(join(dest, 'logs', 'main.log'), 'utf8')).toBe('started from %USERPROFILE%\\AppData\\Local\\Programs\\StreamCut token=***\n')
      expect(readFileSync(join(dest, 'settings.json'), 'utf8')).not.toContain('Bob')
      expect(readFileSync(join(dest, 'system.txt'), 'utf8')).toContain('GPU: Intel')
      expect(readFileSync(join(dest, 'README.txt'), 'utf8')).toContain('Личные данные удалены')
    }
  })

  it('zip of an empty list is still valid', async () => {
    expect((await zip([])).readUInt32LE(0)).toBe(0x06054b50)
  })
})
