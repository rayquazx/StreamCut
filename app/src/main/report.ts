// «Собрать отчёт об ошибке»: logs + versions + Windows + GPU + settings in one zip on the Desktop,
// with personal data removed (profile path, user name, tokens). The friend just sends the zip.
// Everything is async: building the report must not freeze the main process (and the window).
import { open, writeFile } from 'node:fs/promises'
import { basename, join } from 'node:path'
import { promisify } from 'node:util'
import { crc32, deflateRaw } from 'node:zlib'

const deflate = promisify(deflateRaw)

const LOG_TAIL_BYTES = 4 * 1024 * 1024

/** Removes what identifies the user: profile folder, user name, engine tokens. */
export function redact(text: string, home: string, user: string): string {
  let out = text
  const homes = [home, home.replace(/\\/g, '/'), home.replace(/\\/g, '\\\\')].filter((h, i, a) => h && a.indexOf(h) === i)
  for (const h of homes) out = out.split(h).join('%USERPROFILE%')
  for (const h of homes) out = out.replace(new RegExp(escapeRe(h), 'gi'), '%USERPROFILE%') // C:\users\… in other casing
  if (user && user.length >= 2) out = out.replace(new RegExp(`(?<![\\p{L}\\p{N}])${escapeRe(user)}(?![\\p{L}\\p{N}])`, 'giu'), '<user>')
  out = out.replace(/(token=)[^&\s"']+/gi, '$1***')
  out = out.replace(/(X-Engine-Token["':\s]+)[0-9a-f]{16,}/gi, '$1***')
  out = out.replace(/(STREAMCUT_ENGINE_TOKEN["'=:\s]+)[0-9a-f]{16,}/gi, '$1***')
  out = out.replace(/\b[0-9a-f]{48}\b/g, '***') // per-launch engine token (24 random bytes, hex)
  out = out.replace(/\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b/g, '***')
  return out
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** Last `max` bytes of a text file (whole lines), or null when absent. Reads only those bytes. */
export async function tail(file: string, max = LOG_TAIL_BYTES): Promise<string | null> {
  let fh
  try {
    fh = await open(file, 'r')
  } catch {
    return null // absent (or locked): the report just goes without this file
  }
  let buf: Buffer
  let size: number
  try {
    size = (await fh.stat()).size
    const length = Math.min(size, max)
    buf = Buffer.alloc(length)
    await fh.read(buf, 0, length, size - length)
  } finally {
    await fh.close()
  }
  if (size <= max) return buf.toString('utf8')
  const text = buf.toString('utf8')
  return `[… first ${size - max} bytes skipped …]\n` + text.slice(text.indexOf('\n') + 1)
}

/** Minimal zip writer (deflate, UTF-8 names): enough for a handful of text files, no dependency. */
export async function zip(files: Array<{ name: string; data: Buffer | string }>, date = new Date()): Promise<Buffer> {
  const dosTime = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1)
  const dosDate = ((date.getFullYear() - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate()
  const locals: Buffer[] = []
  const centrals: Buffer[] = []
  let offset = 0
  for (const f of files) {
    const raw = typeof f.data === 'string' ? Buffer.from(f.data, 'utf8') : f.data
    const packed = await deflate(raw)
    const name = Buffer.from(f.name, 'utf8')
    const crc = crc32(raw)
    const local = Buffer.alloc(30)
    local.writeUInt32LE(0x04034b50, 0)
    local.writeUInt16LE(20, 4)
    local.writeUInt16LE(0x0800, 6) // UTF-8 names
    local.writeUInt16LE(8, 8) // deflate
    local.writeUInt16LE(dosTime, 10)
    local.writeUInt16LE(dosDate, 12)
    local.writeUInt32LE(crc, 14)
    local.writeUInt32LE(packed.length, 18)
    local.writeUInt32LE(raw.length, 22)
    local.writeUInt16LE(name.length, 26)
    const central = Buffer.alloc(46)
    central.writeUInt32LE(0x02014b50, 0)
    central.writeUInt16LE(20, 4)
    central.writeUInt16LE(20, 6)
    central.writeUInt16LE(0x0800, 8)
    central.writeUInt16LE(8, 10)
    central.writeUInt16LE(dosTime, 12)
    central.writeUInt16LE(dosDate, 14)
    central.writeUInt32LE(crc, 16)
    central.writeUInt32LE(packed.length, 20)
    central.writeUInt32LE(raw.length, 24)
    central.writeUInt16LE(name.length, 28)
    central.writeUInt32LE(offset, 42)
    locals.push(local, name, packed)
    centrals.push(central, name)
    offset += local.length + name.length + packed.length
  }
  const centralSize = centrals.reduce((n, b) => n + b.length, 0)
  const end = Buffer.alloc(22)
  end.writeUInt32LE(0x06054b50, 0)
  end.writeUInt16LE(files.length, 8)
  end.writeUInt16LE(files.length, 10)
  end.writeUInt32LE(centralSize, 12)
  end.writeUInt32LE(offset, 16)
  return Buffer.concat([...locals, ...centrals, end])
}

export interface ReportInput {
  logDir: string
  settingsFile: string
  desktop: string
  home: string
  user: string
  /** Text about the app, Windows, CPU/RAM, GPUs (built by the caller from Electron APIs). */
  system: string
  /** Engine answers (health, /system, /encoders) or the reason they are missing. */
  engine: Record<string, unknown>
  now?: Date
}

/** Writes the report zip and returns its path. */
export async function writeReport(r: ReportInput): Promise<string> {
  const clean = (s: string) => redact(s, r.home, r.user)
  const files: Array<{ name: string; data: string }> = [
    { name: 'system.txt', data: clean(r.system) },
    { name: 'engine.json', data: clean(JSON.stringify(r.engine, null, 2)) },
  ]
  const settings = await tail(r.settingsFile)
  if (settings) files.push({ name: 'settings.json', data: clean(settings) })
  for (const log of ['main.log', 'engine.log', 'main.old.log', 'engine.log.1']) {
    const text = await tail(join(r.logDir, log))
    if (text) files.push({ name: `logs/${basename(log)}`, data: clean(text) })
  }
  files.push({
    name: 'README.txt',
    data: 'Отчёт StreamCut об ошибке. Личные данные удалены: путь профиля заменён на %USERPROFILE%, имя пользователя на <user>, токены на ***.\nОтправьте этот файл автору программы.\n',
  })
  const now = r.now ?? new Date()
  const stamp = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, '0')}${String(now.getDate()).padStart(2, '0')}-${String(now.getHours()).padStart(2, '0')}${String(now.getMinutes()).padStart(2, '0')}`
  const out = join(r.desktop, `StreamCut-report-${stamp}.zip`)
  await writeFile(out, await zip(files, now))
  return out
}
