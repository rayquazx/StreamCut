// Reliability on someone else's PC: crash dialogs with the log path instead of a silent exit,
// and a start-up check of the bundled tools and writable folders (messages in Russian, the UI language).
import { accessSync, constants, existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

export interface PreflightInput {
  packaged: boolean
  platform: NodeJS.Platform
  pythonPath: string
  engineDir: string
  /** STREAMCUT_FFMPEG / STREAMCUT_FFPROBE from runtimePaths (installed app only). */
  ffmpeg?: string
  ffprobe?: string
  dataDir: string
  /** settings.json values (null = default under Videos). */
  projectsDir?: unknown
  exportDir?: unknown
  videosDir?: string
}

/** Most common reason for a vanished/blocked engine file on someone else's PC. */
export const ANTIVIRUS_HINT =
  'Файл движка не найден или заблокирован — скорее всего, его удалил антивирус. Добавьте папку StreamCut в исключения антивируса (в Защитнике Windows: «Защита от вирусов и угроз» → «Исключения»), восстановите файл из карантина или переустановите StreamCut.'

/** Folder is usable when it can be created and a file written into it. */
export function isWritable(dir: string): boolean {
  try {
    mkdirSync(dir, { recursive: true })
    accessSync(dir, constants.W_OK)
    const probe = join(dir, `.streamcut-write-test-${process.pid}`)
    writeFileSync(probe, '')
    rmSync(probe, { force: true })
    return true
  } catch {
    return false
  }
}

/** Default Videos folder (the engine uses the same: ~/Videos, ~/Movies on macOS). */
export function defaultVideosDir(platform: NodeJS.Platform, home = homedir()): string {
  return join(home, platform === 'darwin' ? 'Movies' : 'Videos')
}

/** Problems that would break the app, as user-facing Russian lines (empty = all good). */
export function preflight(input: PreflightInput, writable: (dir: string) => boolean = isWritable): string[] {
  const problems: string[] = []
  if (input.packaged) {
    const broken = 'Установка повреждена — переустановите StreamCut.'
    // exe files are what antivirus quarantines; missing .py sources mean a broken install
    if (!existsSync(input.pythonPath)) problems.push(`Не найден встроенный Python (${input.pythonPath}). ${ANTIVIRUS_HINT}`)
    if (!existsSync(join(input.engineDir, 'streamcut_engine'))) problems.push(`Не найден движок (${input.engineDir}). ${broken}`)
    if (!input.ffmpeg || !existsSync(input.ffmpeg)) problems.push(`Не найден ffmpeg (${input.ffmpeg ?? 'resources\\ffmpeg'}). ${ANTIVIRUS_HINT}`)
    if (input.ffprobe && !existsSync(input.ffprobe)) problems.push(`Не найден ffprobe (${input.ffprobe}). ${ANTIVIRUS_HINT}`)
  }
  const videos = input.videosDir ?? defaultVideosDir(input.platform)
  const folders: Array<[string, string]> = [
    ['Папка данных (настройки, логи, модели)', input.dataDir],
    ['Папка проектов', typeof input.projectsDir === 'string' && input.projectsDir ? input.projectsDir : join(videos, 'StreamCut')],
    ['Папка экспорта', typeof input.exportDir === 'string' && input.exportDir ? input.exportDir : join(videos, 'StreamCut')],
  ]
  const seen = new Set<string>()
  for (const [label, dir] of folders) {
    if (seen.has(dir)) continue
    seen.add(dir)
    if (!writable(dir)) problems.push(`${label} недоступна для записи: ${dir}. Выберите другую папку в Настройках или проверьте права и защиту от программ-вымогателей («Контролируемый доступ к папкам»).`)
  }
  return problems
}

/** Text of the crash dialog. */
export function crashMessage(err: unknown, logDir: string): string {
  const text = err instanceof Error ? (err.stack ?? err.message) : String(err)
  return `StreamCut столкнулся с непредвиденной ошибкой.\n\n${text.split('\n').slice(0, 8).join('\n')}\n\nПодробности в логах: ${logDir}\n(main.log и engine.log — приложите их, если пишете об ошибке).`
}

/** Text shown when the engine could not be started (after the automatic restarts). */
export function engineFailedMessage(errorCode: string | null, detail: string | null, logDir: string): string {
  const reason =
    errorCode === 'python_missing' || errorCode === 'engine_blocked'
      ? `${ANTIVIRUS_HINT}`
      : errorCode === 'engine_start_timeout'
        ? 'Движок не ответил вовремя. Часто так бывает при первом запуске, пока антивирус проверяет файлы: нажмите «Перезапустить».'
        : 'Процесс движка завершился с ошибкой.'
  const tail = (detail ?? '').split('\n').filter(Boolean).slice(-6).join('\n')
  return `Не удалось запустить движок обработки видео.\n\n${reason}${tail ? `\n\nПоследние строки лога:\n${tail}` : ''}\n\nЛоги: ${logDir}`
}
