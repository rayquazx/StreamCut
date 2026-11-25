// Minimal file logger for the main process (logs/main.log next to engine.log).
import { createWriteStream, mkdirSync, type WriteStream } from 'node:fs'
import { join } from 'node:path'

let stream: WriteStream | null = null

export function initLogger(logDir: string): string {
  mkdirSync(logDir, { recursive: true })
  const file = join(logDir, 'main.log')
  stream = createWriteStream(file, { flags: 'a' })
  return file
}

function write(level: string, args: unknown[]): void {
  const text = args.map((a) => (a instanceof Error ? a.stack : typeof a === 'string' ? a : JSON.stringify(a))).join(' ')
  const line = `${new Date().toISOString()} ${level.padEnd(5)} ${text}`
  stream?.write(line + '\n')
  if (level === 'ERROR') console.error(line)
  else console.log(line)
}

export const log = {
  info: (...args: unknown[]) => write('INFO', args),
  warn: (...args: unknown[]) => write('WARN', args),
  error: (...args: unknown[]) => write('ERROR', args),
}
